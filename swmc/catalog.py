"""پوشه‌ها و منابع. هر تغییر در همان تراکنش در audit_logs ثبت می‌شود.

کنترل دسترسی با لایهٔ رابط است؛ این توابع فقط actor را ثبت می‌کنند.
"""
import json
import uuid

from . import links, media

MAX_DEPTH = 8
PUBLIC_RIGHTS = ("public_domain", "open_license", "permission_granted", "user_upload_authorized")


def _audit(conn, actor, action, target, **details):
    conn.execute("INSERT INTO audit_logs(actor_id,action,target_uuid,details) VALUES(?,?,?,?)",
                 (actor, action, target, json.dumps(details, ensure_ascii=False)))


def _path(conn, node_id):
    """از خود پوشه تا ریشه؛ پوشهٔ حذف‌شده در مسیر = خطا."""
    path = []
    while node_id is not None:
        row = conn.execute("SELECT parent_id, deleted_at, uuid FROM nodes WHERE id=?", (node_id,)).fetchone()
        if row is None or row[1] is not None:
            raise LookupError("پوشه وجود ندارد یا حذف شده است")
        path.append((node_id, row[2]))
        node_id = row[0]
    return path


def add_folder(conn, actor, title, parent_id=None) -> int:
    if not title.strip() or len(title) > 200:
        raise ValueError("عنوان خالی یا بیش از حد بلند است")
    with conn:
        parents = _path(conn, parent_id)
        if len(parents) >= MAX_DEPTH:
            raise ValueError("عمق پوشه بیش از حد است")
        uid = str(uuid.uuid4())
        node_id = conn.execute("INSERT INTO nodes(uuid,parent_id,title) VALUES(?,?,?)",
                               (uid, parent_id, title.strip())).lastrowid
        _audit(conn, actor, "folder.add", uid, title=title.strip(), parent=parents[0][1] if parents else None)
    return node_id


def set_folder_deleted(conn, actor, node_id, deleted: bool):
    """حذف نرم و بازگردانی؛ زیرمجموعه‌ها دست نمی‌خورند ولی پنهان می‌شوند."""
    with conn:
        row = conn.execute("SELECT uuid FROM nodes WHERE id=?", (node_id,)).fetchone()
        if row is None:
            raise LookupError("پوشه وجود ندارد")
        conn.execute("UPDATE nodes SET deleted_at=CASE WHEN ? THEN CURRENT_TIMESTAMP END WHERE id=?",
                     (deleted, node_id))
        _audit(conn, actor, "folder.delete" if deleted else "folder.restore", row[0])


def rename_folder(conn, actor, node_id, title):
    if not title.strip() or len(title) > 200:
        raise ValueError("عنوان خالی یا بیش از حد بلند است")
    with conn:
        uid = _path(conn, node_id)[0][1]
        conn.execute("UPDATE nodes SET title=? WHERE id=?", (title.strip(), node_id))
        _audit(conn, actor, "folder.rename", uid, title=title.strip())


def _height(conn, node_id) -> int:
    children = conn.execute("SELECT id FROM nodes WHERE parent_id=?", (node_id,)).fetchall()
    return 1 + max((_height(conn, c[0]) for c in children), default=0)


def move_folder(conn, actor, node_id, parent_id=None):
    with conn:
        uid = _path(conn, node_id)[0][1]
        parents = _path(conn, parent_id)
        if any(i == node_id for i, _ in parents):
            raise ValueError("پوشه را نمی‌توان داخل خودش برد")
        if len(parents) + _height(conn, node_id) > MAX_DEPTH:
            raise ValueError("عمق پوشه بیش از حد است")
        conn.execute("UPDATE nodes SET parent_id=? WHERE id=?", (parent_id, node_id))
        _audit(conn, actor, "folder.move", uid, parent=parents[0][1] if parents else None)


def set_premium(conn, actor, resource_id, value: bool):
    _update(conn, actor, resource_id, "premium", int(value))


def repair_keywords_once(conn, fix) -> int:
    """یک بار: کلیدواژه‌های PDF که برعکس ذخیره شده‌اند؛ آن منابع دوباره دسته‌بندی می‌شوند."""
    if conn.execute("SELECT 1 FROM settings WHERE key='keywords_repaired'").fetchone():
        return 0
    changed = 0
    for rid, old in conn.execute("SELECT id,keywords FROM resources WHERE keywords!='' AND deleted_at IS NULL "
                                 "AND mime_type='application/pdf'").fetchall():
        new = fix(old)
        if new != old:
            _update(conn, 0, rid, "keywords", new)
            with conn:
                conn.execute("DELETE FROM enrich WHERE resource_id=?", (rid,))
            changed += 1
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES('keywords_repaired','1')")
    return changed


# پوشه‌های درسی پیش‌فرض برای /addfolders؛ نام‌ها باید در واژه‌نامه شناخته شوند
SUBJECTS = ("آناتومی", "فیزیولوژی", "بیوشیمی", "بافت شناسی", "جنین شناسی", "ژنتیک", "میکروب شناسی", "ویروس شناسی",
            "انگل شناسی", "قارچ شناسی", "ایمنی شناسی", "پاتولوژی", "فارماکولوژی", "آمار", "قلب", "تنفس", "گوارش",
            "کلیه", "غدد", "اعصاب", "خون", "داخلی", "جراحی", "کودکان", "تولیدمثل", "روانپزشکی", "پوست", "چشم",
            "گوش و حلق و بینی", "رادیولوژی", "اخلاق پزشکی", "ورودی")


def add_folders(conn, actor, titles, parent=None) -> tuple:
    """(ساخته‌شده‌ها به شکل [(شماره، نام)]، تعداد تکراری‌ها). نام تکراری در همان سطح دوباره ساخته نمی‌شود."""
    def same(title):
        return "".join(title.replace("\u200c", " ").split()).casefold()

    have = {same(r[0]) for r in conn.execute("SELECT title FROM nodes WHERE parent_id IS ? AND deleted_at IS NULL", (parent,))}
    made, skipped = [], 0
    for title in (" ".join(t.split()) for t in titles):
        if not title:
            continue
        if same(title) in have:
            skipped += 1
            continue
        made.append((add_folder(conn, actor, title, parent), title))
        have.add(same(title))
    return made, skipped


def add_resource(conn, actor, node_id, title, file_name, **meta) -> int:
    allowed = {"mime_type", "size_bytes", "sha256", "source_chat_id", "source_message_id", "tags"}
    if set(meta) - allowed:
        raise ValueError("فیلد ناشناخته")
    if media.is_video(meta.get("mime_type"), file_name):  # تنها راه ورود منبع
        raise ValueError(media.REFUSED)
    with conn:
        folder = _path(conn, node_id)
        if not folder:
            raise ValueError("منبع باید داخل یک پوشه باشد")
        uid = str(uuid.uuid4())
        file_name = links.clean_name(file_name)  # تنها راه ورود منبع
        title = links.clean(title) or file_name
        fields = {"uuid": uid, "node_id": node_id, "title": title, "file_name": file_name, **meta}
        rid = conn.execute(f"INSERT INTO resources({','.join(fields)}) VALUES({','.join('?' * len(fields))})",
                           list(fields.values())).lastrowid
        _audit(conn, actor, "resource.add", uid, folder=folder[0][1], title=title, file_name=file_name, **meta)
    return rid


def _update(conn, actor, resource_id, column, value):
    with conn:
        row = conn.execute("SELECT uuid FROM resources WHERE id=?", (resource_id,)).fetchone()
        if row is None:
            raise LookupError("منبع وجود ندارد")
        conn.execute(f"UPDATE resources SET {column}=? WHERE id=?", (value, resource_id))
        _audit(conn, actor, f"resource.{column}", row[0], value=value)


def move_resource(conn, actor, resource_id, node_id):
    with conn:
        folder = _path(conn, node_id)
        row = conn.execute("SELECT uuid FROM resources WHERE id=?", (resource_id,)).fetchone()
        if row is None or not folder:
            raise LookupError("منبع یا پوشه پیدا نشد")
        conn.execute("UPDATE resources SET node_id=? WHERE id=?", (node_id, resource_id))
        _audit(conn, actor, "resource.move", row[0], folder=folder[0][1])


def set_rights(conn, actor, resource_id, status):
    _update(conn, actor, resource_id, "rights_status", status)


DEFAULT_RIGHTS = "public_domain"


def default_rights_once(conn):
    """یک بار: منابع قدیمیِ «نامشخص» مجوز پیش‌فرض می‌گیرند؛ انتخاب‌های بعدی مدیر دست نمی‌خورد."""
    if conn.execute("SELECT 1 FROM settings WHERE key='default_rights'").fetchone():
        return
    for (rid,) in conn.execute("SELECT id FROM resources WHERE rights_status='unknown' AND deleted_at IS NULL").fetchall():
        set_rights(conn, 0, rid, DEFAULT_RIGHTS)
    with conn:
        conn.execute("INSERT INTO settings VALUES('default_rights','1')")


def set_publish(conn, actor, resource_id, status):
    if status == "published":
        row = conn.execute("SELECT rights_status FROM resources WHERE id=?", (resource_id,)).fetchone()
        if row is None or row[0] not in PUBLIC_RIGHTS:
            raise ValueError("بدون مجوز معتبر قابل انتشار نیست")
    _update(conn, actor, resource_id, "publish_status", status)


def visible_resources(conn, node_id):
    """فقط منابع منتشرشده، دارای مجوز و در مسیر حذف‌نشده."""
    try:
        _path(conn, node_id)
    except LookupError:
        return []
    marks = ",".join("?" * len(PUBLIC_RIGHTS))
    return conn.execute(
        f"SELECT id, title FROM resources WHERE node_id=? AND deleted_at IS NULL "
        f"AND publish_status='published' AND rights_status IN ({marks}) "
        # تازه‌ترین سند حقوقی: منع بازنشر یا گذشتن تاریخ مجوز، منبع را پنهان می‌کند
        f"AND NOT EXISTS (SELECT 1 FROM rights_records x WHERE x.id=(SELECT MAX(id) FROM rights_records "
        f"WHERE resource_uuid=resources.uuid) AND (x.may_distribute=0 "
        f"OR (x.expires_on!='' AND x.expires_on<date('now')))) ORDER BY id",
        (node_id, *PUBLIC_RIGHTS)).fetchall()
