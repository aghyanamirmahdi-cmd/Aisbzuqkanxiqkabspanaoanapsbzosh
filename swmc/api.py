"""API مرکزی نسخهٔ ۱ (REST/JSON). فقط روی 127.0.0.1؛ برای دسترسی بیرونی reverse proxy با TLS لازم است.

کلید هر کلاینت فقط یک بار نشان داده می‌شود و در دیتابیس فقط هش آن می‌ماند.
"""
import hashlib
import json
import logging
import re
import secrets
import threading
from . import subsystem_manager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import admin, catalog, library, meta, search, status, ui
from .logsafe import redact

log = logging.getLogger(__name__)
SCOPES = ("read", "deliver", "copy", "admin")
PAGE, MAX_PAGE, MAX_BODY = 20, 1000, 4096


class ApiError(Exception):
    def __init__(self, code, name, message):
        super().__init__(message)
        self.code, self.name = code, name


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def add_client(conn, actor, name, scopes=("read",)):
    if not name.strip() or len(name) > 60 or not set(scopes) <= set(SCOPES):
        raise ValueError("نام یا دسترسی نامعتبر است")
    key = "swmc_" + secrets.token_urlsafe(32)
    with conn:
        cid = conn.execute("INSERT INTO api_clients(name,key_hash,scopes) VALUES(?,?,?)",
                           (name, _hash(key), " ".join(scopes))).lastrowid
        catalog._audit(conn, actor, "api.client_add", str(cid), name=name, scopes=list(scopes))
    return cid, key


def revoke(conn, actor, cid):
    with conn:
        if not conn.execute("UPDATE api_clients SET revoked_at=CURRENT_TIMESTAMP WHERE id=? AND revoked_at IS NULL",
                            (cid,)).rowcount:
            raise LookupError("کلاینت فعالی با این شماره نیست")
        catalog._audit(conn, actor, "api.client_revoke", str(cid))


def listing(conn) -> str:
    rows = conn.execute("SELECT id,name,scopes,revoked_at FROM api_clients ORDER BY id").fetchall()
    return "\n".join(f"{i} | {n} | {s}{' | لغوشده' if r else ''}" for i, n, s, r in rows) or "کلاینتی نداریم."


def _number(value, low=0, high=2**62):
    if not re.fullmatch(r"[0-9]{1,19}", str(value)) or not low <= int(value) <= high:
        raise ApiError(400, "invalid_parameter", "عدد نامعتبر")
    return int(value)


def _visible(conn, uid):
    """شمارهٔ داخلی منبع قابل‌نمایش؛ پنهان و ناموجود هر دو 404 می‌دهند."""
    row = conn.execute("SELECT id,node_id FROM resources WHERE uuid=?", (uid,)).fetchone()
    if not row or row[0] not in [r[0] for r in catalog.visible_resources(conn, row[1])]:
        raise ApiError(404, "not_found", "منبع پیدا نشد")
    return row[0]


def _resource(conn, rid):
    extra = dict(zip(meta.FIELDS, conn.execute(
        f"SELECT {','.join(meta.FIELDS)} FROM resources WHERE id=?", (rid,)).fetchone()))
    newer = meta.newer(conn, rid)
    if newer and library.visible(conn, [newer]):
        extra["newer_id"] = conn.execute("SELECT uuid FROM resources WHERE id=?", (newer,)).fetchone()[0]
    extra |= {"origin": meta.origin(conn, rid), "version": meta.version_number(conn, rid)}
    uid, title, name, mime, size, premium, rights, created, folder = conn.execute(
        "SELECT r.uuid,r.title,r.file_name,r.mime_type,r.size_bytes,r.premium,r.rights_status,r.created_at,n.uuid "
        "FROM resources r JOIN nodes n ON n.id=r.node_id WHERE r.id=?", (rid,)).fetchone()
    return {"id": uid, "title": title, "file_name": name, "mime_type": mime, "size_bytes": size,
            "premium": bool(premium), "rights_status": rights, "created_at": created, "folder_id": folder, **extra}


def _folder(conn, uid):
    row = conn.execute("SELECT id FROM nodes WHERE uuid=?", (uid,)).fetchone()
    try:
        if row:
            catalog._path(conn, row[0])
            return row[0]
    except LookupError:
        pass
    raise ApiError(404, "not_found", "پوشه پیدا نشد")


def openapi() -> dict:
    def op(summary, *params):
        return {"summary": summary, "security": [{"key": []}], "parameters": [
            {"name": n, "in": where, "required": where == "path", "schema": {"type": "string"}} for n, where in params],
            "responses": {"200": {"description": "OK"}, "default": {"description": "{error: {code, message}}"}}}

    def post(summary, required, *params):
        doc = op(summary, *params)
        doc["requestBody"] = {"required": True, "content": {"application/json": {"schema": {
            "type": "object", "required": list(required),
            "properties": {n: {"type": kind} for n, kind in required.items()}}}}}
        return doc

    filters = [(n, "query") for n in search.FILTERS]
    more = {
        "/api/v1/catalog/disciplines": {"get": op("پوشه‌های ریشه (رشته‌ها)")},
        "/api/v1/catalog/courses": {"get": op("پوشه‌های سطح دوم (درس‌ها)")},
        "/api/v1/resources/{id}/report": {"post": post("گزارش خرابی یا حقوق (scope: deliver)",
                                                       {"user_id": "integer", "message": "string"}, ("id", "path"))},
        "/api/v1/resources/{id}/locations": {"post": post(
            "آدرس پیام آرشیو برای ربات جایگزینِ عضو آرشیو (scope: copy)", {"user_id": "integer"}, ("id", "path"))},
        "/api/v1/jobs/{id}": {"get": op("وضعیت job (scope: admin)", ("id", "path"))},
        "/api/v1/admin/storage/health": {"get": op("سلامت مخازن (scope: admin)")},
        "/api/v1/admin/resources/{id}/approve": {"post": post("ثبت مجوز و انتشار (scope: admin)",
                                                              {"rights_status": "string"}, ("id", "path"))},
    }
    deliver = op("ارسال فایل به کاربر ربات کتابخانه (scope: deliver)", ("id", "path"))
    deliver["requestBody"] = {"required": True, "content": {"application/json": {"schema": {
        "type": "object", "required": ["user_id"], "properties": {"user_id": {"type": "integer"}}}}}}
    document = {"openapi": "3.0.3", "info": {"title": "SWMC Library API", "version": "1"},
            "components": {"securitySchemes": {"key": {"type": "http", "scheme": "bearer"}}},
            "paths": {"/api/v1/catalog/folders": {"get": op("زیرپوشه‌ها", ("parent", "query"))},
                      "/api/v1/resources": {"get": op("فهرست و جست‌وجو", ("q", "query"), ("folder", "query"),
                                                      ("kind", "query"), ("page", "query"), *filters)},
                      "/api/v1/resources/{id}": {"get": op("جزئیات", ("id", "path"))},
                      "/api/v1/resources/{id}/deliveries": {"post": deliver}}}
    document["paths"].update(more)
    return document


class Api:
    """send(user_id, chat_id, message_id, caption): کپی پیام آرشیو برای کاربر."""

    def __init__(self, conn, send, admin_ids=frozenset(), free_limit=0):
        self.conn, self.send, self.admin_ids, self.free_limit = conn, send, admin_ids, free_limit
        self.lock = threading.Lock()
        self.requests = status.RateLimit(60, 60)
        self.deliveries = status.RateLimit(10, 60)

    def handle(self, method, target, authorization, body=b""):
        try:
            url = urlsplit(target)
            if method == "GET" and url.path == "/api/v1/openapi.json":
                return 200, openapi()
            with self.lock:
                if not subsystem_manager.enabled(self.conn, "library"):
                    return 503, {"error": {"code": "library_off", "message": subsystem_manager.OFF_NOTICE}}
                return 200, self._route(method, url, authorization, body)
        except ApiError as error:
            return error.code, {"error": {"code": error.name, "message": str(error)}}
        except Exception as error:  # جزئیات داخلی به کلاینت داده نمی‌شود
            log.warning("api: %s", redact(error))
            return 500, {"error": {"code": "internal", "message": "خطای داخلی"}}

    def _client(self, authorization, scope):
        key = (authorization or "").removeprefix("Bearer ")
        row = self.conn.execute("SELECT id,scopes FROM api_clients WHERE key_hash=? AND revoked_at IS NULL",
                                (_hash(key),)).fetchone()
        if not row:
            raise ApiError(401, "unauthorized", "کلید نامعتبر")
        if not self.requests.allow(row[0]):
            raise ApiError(429, "rate_limited", "درخواست بیش از حد")
        if scope not in row[1].split():
            raise ApiError(403, "forbidden", "این کلاینت دسترسی لازم را ندارد")
        return row[0]

    def _route(self, method, url, authorization, body):
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        delivery = re.fullmatch(r"/api/v1/resources/([0-9a-f-]{36})/deliveries", url.path)
        single = re.fullmatch(r"/api/v1/resources/([0-9a-f-]{36})", url.path)
        conn = self.conn
        action = re.fullmatch(r"/api/v1/resources/([0-9a-f-]{36})/(report|locations)", url.path)
        approve = re.fullmatch(r"/api/v1/admin/resources/([0-9a-f-]{36})/approve", url.path)
        job = re.fullmatch(r"/api/v1/jobs/([0-9]{1,12})", url.path)
        if method == "POST" and action and action[2] == "report":
            self._client(authorization, "deliver")
            return self._report(action[1], body)
        if method == "POST" and action:
            return self._locate(self._client(authorization, "copy"), action[1], body)
        if method == "POST" and approve:
            return self._approve(self._client(authorization, "admin"), approve[1], body)
        if method == "GET" and job:
            self._client(authorization, "admin")
            row = conn.execute("SELECT j.state,j.retry_count,j.error,r.uuid FROM ingestion_jobs j "
                               "JOIN resources r ON r.id=j.resource_id WHERE j.id=?", (int(job[1]),)).fetchone()
            if not row:
                raise ApiError(404, "not_found", "job پیدا نشد")
            return {"id": int(job[1]), "state": row[0], "retry_count": row[1], "error": row[2], "resource_id": row[3]}
        if method == "GET" and url.path == "/api/v1/admin/storage/health":
            self._client(authorization, "admin")
            return admin.stats(conn)
        level = {"/api/v1/catalog/disciplines": "n.parent_id IS NULL",
                 "/api/v1/catalog/courses": "p.parent_id IS NULL AND p.deleted_at IS NULL"}.get(url.path)
        if method == "GET" and level:
            self._client(authorization, "read")
            rows = conn.execute("SELECT n.uuid,n.title,p.uuid FROM nodes n LEFT JOIN nodes p ON p.id=n.parent_id "
                                f"WHERE n.deleted_at IS NULL AND {level} ORDER BY n.id").fetchall()
            return {"items": [{"id": u, "title": t, "parent_id": p} for u, t, p in rows]}
        if method == "POST" and delivery:
            return self._deliver(self._client(authorization, "deliver"), delivery[1], body)
        if method == "GET" and single:
            self._client(authorization, "read")
            return _resource(conn, _visible(conn, single[1]))
        if method == "GET" and url.path == "/api/v1/catalog/folders":
            self._client(authorization, "read")
            parent = _folder(conn, query["parent"]) if "parent" in query else None
            rows = conn.execute("SELECT uuid,title FROM nodes WHERE parent_id IS ? AND deleted_at IS NULL "
                                "ORDER BY id", (parent,)).fetchall()
            return {"items": [{"id": u, "title": t} for u, t in rows]}
        if method == "GET" and url.path == "/api/v1/resources":
            self._client(authorization, "read")
            return self._list(query)
        raise ApiError(404, "not_found", "مسیر وجود ندارد")

    def _list(self, query):
        conn = self.conn
        page = _number(query.get("page", 1), 1, MAX_PAGE)
        folder = _folder(conn, query["folder"]) if "folder" in query else None
        kind = query.get("kind")
        if kind is not None and kind not in search.KINDS:
            raise ApiError(400, "invalid_parameter", "kind نامعتبر")
        offset = (page - 1) * PAGE
        filters = {k: query[k][:100] for k in search.FILTERS if query.get(k)}
        if query.get("q"):
            found = search.find(conn, query["q"][:100], PAGE + 1, offset, folder, kind, filters)
            ids = [r[0] for r in found]
        else:
            inside = None if folder is None else search._subtree(conn, folder)
            ids, seen = [], {}
            where = "".join(f" AND {k}=?" for k in filters)  # نام ستون فقط از search.FILTERS
            for rid, node, name in conn.execute("SELECT id,node_id,file_name FROM resources "
                                                f"WHERE publish_status='published'{where} ORDER BY id DESC",
                                                tuple(filters.values())).fetchall():
                if inside is not None and node not in inside:
                    continue
                if kind and not name.lower().endswith(search.KINDS[kind][1]):
                    continue
                if node not in seen:
                    seen[node] = {r[0] for r in catalog.visible_resources(conn, node)}
                if rid in seen[node]:
                    ids.append(rid)
            ids = ids[offset:offset + PAGE + 1]
        return {"page": page, "has_more": len(ids) > PAGE, "items": [_resource(conn, i) for i in ids[:PAGE]]}

    @staticmethod
    def _body(body):
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ApiError(400, "invalid_body", "بدنه باید JSON باشد")
        return data

    def _entitled(self, rid, user):
        if user in self.admin_ids:
            return
        if ui.locked(self.conn, rid, user):
            raise ApiError(403, "premium_required", "این منبع ویژهٔ مشترکان است")
        if library.quota_left(self.conn, user, self.free_limit) == 0:
            raise ApiError(429, "quota_exceeded", "سهمیهٔ روزانه تمام شده است")

    def _locate(self, client_id, uid, body):
        """برای ربات جایگزین: خودش copyMessage می‌کند و به ربات اصلی وابسته نیست."""
        user = _number(self._body(body).get("user_id"), 1)
        rid = _visible(self.conn, uid)
        self._entitled(rid, user)
        if not self.deliveries.allow((client_id, user)):
            raise ApiError(429, "rate_limited", "دریافت بیش از حد")
        title, found = ui.copies(self.conn, rid)
        library.record(self.conn, user, rid)
        return {"caption": title, "copies": [{"chat_id": c, "message_id": m} for c, m in found]}

    def _report(self, uid, body):
        data = self._body(body)
        user = _number(data.get("user_id"), 1)
        try:
            number = library.report(self.conn, user, "problem", str(data.get("message", "")),
                                    _visible(self.conn, uid))
        except ValueError as error:
            raise ApiError(400, "invalid_parameter", str(error)) from None
        return {"report_id": number}

    def _approve(self, client_id, uid, body):
        rights = self._body(body).get("rights_status")
        if rights not in catalog.PUBLIC_RIGHTS:
            raise ApiError(400, "invalid_parameter", "rights_status قابل انتشار نیست")
        row = self.conn.execute("SELECT id FROM resources WHERE uuid=? AND deleted_at IS NULL", (uid,)).fetchone()
        if not row:
            raise ApiError(404, "not_found", "منبع پیدا نشد")
        if not self.conn.execute("SELECT 1 FROM ingestion_jobs WHERE resource_id=? AND state='VERIFIED'",
                                 row).fetchone():
            raise ApiError(409, "not_verified", "هنوز در هر دو آرشیو تأیید نشده است")
        catalog.set_rights(self.conn, -client_id, row[0], rights)  # actor منفی = کلاینت API
        catalog.set_publish(self.conn, -client_id, row[0], "published")
        return {"published": True}

    def _deliver(self, client_id, uid, body):
        try:
            user = json.loads(body)["user_id"]
        except (ValueError, KeyError, TypeError):
            raise ApiError(400, "invalid_body", "user_id لازم است") from None
        user = _number(user, 1)
        rid = _visible(self.conn, uid)
        if not self.conn.execute("SELECT 1 FROM users WHERE user_id=?", (user,)).fetchone():
            raise ApiError(409, "user_not_started", "کاربر هنوز ربات کتابخانه را start نکرده است")
        self._entitled(rid, user)
        if not self.deliveries.allow((client_id, user)):
            raise ApiError(429, "rate_limited", "دریافت بیش از حد")
        if not ui.deliver(self.conn, rid, lambda chat, mid, title: self.send(user, chat, mid, title),
                          user, user in self.admin_ids, self.free_limit):
            raise ApiError(502, "delivery_failed", "ارسال ناموفق بود")
        return {"delivered": True}


def server(api, port) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def _serve(self):
            length = self.headers.get("Content-Length", "0")
            if not re.fullmatch(r"[0-9]{1,7}", length) or int(length) > MAX_BODY:
                code, data = 413, {"error": {"code": "too_large", "message": "بدنه بیش از حد است"}}
            else:
                code, data = api.handle(self.command, self.path, self.headers.get("Authorization"),
                                        self.rfile.read(int(length)))
            out = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(out)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(out)

        do_GET = do_POST = _serve

        def log_message(self, *args):  # عبارت جست‌وجو در لاگ نماند
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
