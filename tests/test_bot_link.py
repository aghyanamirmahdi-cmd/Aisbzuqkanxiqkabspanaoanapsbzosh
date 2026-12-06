import os
import sys
import time

import pytest

from app.botlink import protocol, service

SECRET = "s" * 32
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bot"))


@pytest.fixture()
def secret(monkeypatch):
    monkeypatch.setenv("BOT_LINK_SECRET", SECRET)


def _hdr(method, path, secret=SECRET, ts=None):
    ts = str(ts if ts is not None else int(time.time()))
    return {"X-Bot-Link-Ts": ts, "X-Bot-Link-Sig": service.sign(secret, ts, method, path)}


def test_heartbeat_without_csrf_and_status(new_client, owner, secret):
    c = new_client()
    r = c.post("/api/bot-link/heartbeat", csrf=False, json={"name": "mybot", "version": "1.0"},
               headers=_hdr("POST", "/api/bot-link/heartbeat"))
    assert r.status_code == 200 and r.json()["ok"]
    st = owner.get("/api/admin/bot-link/status").json()
    assert st["bot_to_site"]["alive"] and st["bot_to_site"]["bot_name"] == "mybot"
    assert st["secret_configured"]


def test_get_ping_signed(new_client, secret):
    c = new_client()
    assert c.get("/api/bot-link/ping", headers=_hdr("GET", "/api/bot-link/ping")).status_code == 200


@pytest.mark.parametrize("bad", ["wrong-secret", "stale", "missing"])
def test_rejects_bad_signature(new_client, secret, bad):
    c = new_client()
    h = {}
    if bad == "wrong-secret":
        h = _hdr("POST", "/api/bot-link/heartbeat", secret="x" * 32)
    elif bad == "stale":
        h = _hdr("POST", "/api/bot-link/heartbeat", ts=int(time.time()) - 3600)
    assert c.post("/api/bot-link/heartbeat", csrf=False, headers=h, json={}).status_code == 401


def test_signature_is_bound_to_method_and_path(new_client, secret):
    c = new_client()
    assert c.post("/api/bot-link/heartbeat", csrf=False, json={}, headers=_hdr("GET", "/api/bot-link/ping")).status_code == 401


def test_unconfigured_secret_is_503(new_client, monkeypatch):
    monkeypatch.delenv("BOT_LINK_SECRET", raising=False)
    c = new_client()
    assert c.post("/api/bot-link/heartbeat", csrf=False, json={}, headers=_hdr("POST", "/api/bot-link/heartbeat")).status_code == 503


def test_other_posts_still_require_csrf(new_client, user_a):
    assert user_a.post("/api/auth/logout", csrf=False).status_code == 403


def test_admin_endpoints_owner_only(user_a):
    assert user_a.get("/api/admin/bot-link/status").status_code == 403
    assert user_a.post("/api/admin/bot-link/test").status_code == 403


def test_site_to_bot_ping_records_result(owner, monkeypatch, secret):
    monkeypatch.setenv("BOT_PUBLIC_URL", "https://bot.example.com")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://site.example.com")
    seen = []

    class R:
        status_code = 200

        def json(self): return {}

    def fake_get(url, headers=None, timeout=60.0):
        seen.append((url, dict(headers or {})))
        return R()

    monkeypatch.setattr(service, "_get", fake_get)
    res = service.run_cycle(attempts=1, delay=0)
    assert res["bot"]["ok"] and res["self"]["ok"]
    bot_url, bot_headers = seen[0]
    assert bot_url == "https://bot.example.com/ping"
    assert service.verify(SECRET, bot_headers["X-Bot-Link-Ts"], bot_headers["X-Bot-Link-Sig"], "GET", "/ping")
    assert seen[1][0] == "https://site.example.com/health"
    st = owner.get("/api/admin/bot-link/status").json()
    assert st["site_to_bot"]["alive"]


def test_failure_does_not_leak_url_and_retries(monkeypatch, secret):
    monkeypatch.setenv("BOT_PUBLIC_URL", "https://bot.example.com/?token=SECRETVALUE")
    calls = []

    def boom(url, headers=None, timeout=60.0):
        calls.append(1)
        raise RuntimeError("cannot reach " + url)

    monkeypatch.setattr(service, "_get", boom)
    res = service.run_cycle(attempts=3, delay=0)
    assert not res["bot"]["ok"] and len(calls) == 3
    assert "SECRETVALUE" not in str(res) and "SECRETVALUE" not in str(service.load_state())


def test_start_background_is_off_when_nothing_configured(monkeypatch):
    for k in ("BOT_PUBLIC_URL", "PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    assert service.start_background() is None


def test_real_bot_module_against_real_sockets(monkeypatch, secret):
    """ماژول واقعی ربات را روی سوکت واقعی بالا می‌آورد و امضای سایت را روی آن می‌سنجد."""
    import socket
    import urllib.error
    import urllib.request
    import bot_link
    with socket.socket() as s0:
        s0.bind(("127.0.0.1", 0)); port = s0.getsockname()[1]
    link = bot_link.BotLink("http://127.0.0.1:9", SECRET, "t", 240, port)
    link.listen_port = port
    srv = bot_link.ThreadingHTTPServer(("127.0.0.1", port), link._make_handler())
    import threading
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5).status == 200
        hdr = service.signed_headers(SECRET, "GET", f"http://127.0.0.1:{port}/ping")
        req = urllib.request.Request(f"http://127.0.0.1:{port}/ping", headers=hdr)
        assert urllib.request.urlopen(req, timeout=5).status == 200
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/ping", timeout=5)
        assert ei.value.code == 401
        # ربات → سایت: امضای ربات باید با verify سایت سازگار باشد
        ts = "1700000000"
        assert bot_link._sign(SECRET, ts, "POST", "/api/bot-link/heartbeat") == service.sign(SECRET, ts, "POST", "/api/bot-link/heartbeat")
    finally:
        srv.shutdown()


# ───────────── اتصال حساب و تبدیل فایل تلگرام → فایل سایت ─────────────
import hashlib as _hl


def _post(c, path, body):
    return c.post(path, csrf=False, json=body, headers=_hdr("POST", path))


class FakeTG:
    """جایگزین TelegramStorage: بدون شبکه."""
    deleted = []
    data = b"hello telegram"

    def __init__(self, *a, **k): pass
    def forward(self, chat_id, message_id):
        return {"kind": "document", "file_id": "FWD_FILE_ID", "file_unique_id": "UNIQ1", "message_id": 555,
                "chat_id": "-100123", "file_size": len(self.data), "file_name": "note.pdf", "mime_type": "application/pdf"}
    def digest(self, file_id): return _hl.sha256(self.data).hexdigest(), len(self.data)
    def delete(self, mid): FakeTG.deleted.append(mid)


@pytest.fixture()
def fake_tg(monkeypatch):
    import app.files.telegram as tgm
    FakeTG.deleted = []
    monkeypatch.setattr(tgm, "TelegramStorage", FakeTG)
    return FakeTG


def _link(user_a, new_client, tg_id=4242):
    code = user_a.post("/api/bot-link/account/code").json()["code"]
    r = _post(new_client(), "/api/bot-link/link", {"code": code, "telegram_user_id": tg_id, "username": "ali"})
    assert r.status_code == 200, r.text
    return code


def test_link_code_flow(user_a, new_client, secret):
    assert user_a.get("/api/bot-link/account").json()["linked"] is False
    code = _link(user_a, new_client)
    assert user_a.get("/api/bot-link/account").json() == {"linked": True, "username": "ali", "bot_username": ""}
    # کد یک‌بارمصرف است
    assert _post(new_client(), "/api/bot-link/link", {"code": code, "telegram_user_id": 1}).status_code == 400
    assert user_a.delete("/api/bot-link/account").status_code == 204
    assert user_a.get("/api/bot-link/account").json()["linked"] is False


def test_telegram_account_cannot_link_two_users(user_a, user_b, new_client, secret):
    _link(user_a, new_client, 777)
    code = user_b.post("/api/bot-link/account/code").json()["code"]
    assert _post(new_client(), "/api/bot-link/link", {"code": code, "telegram_user_id": 777}).status_code == 409


def test_ingest_requires_link_and_signature(new_client, user_a, secret, fake_tg):
    body = {"telegram_user_id": 9, "chat_id": 9, "message_id": 1, "file_unique_id": "U", "file_size": 10}
    assert _post(new_client(), "/api/bot-link/ingest", body).status_code == 404
    assert new_client().post("/api/bot-link/ingest", csrf=False, json=body).status_code == 401


def test_ingest_creates_site_file_with_file_id_and_download_works(user_a, new_client, secret, fake_tg, monkeypatch):
    _link(user_a, new_client)
    body = {"telegram_user_id": 4242, "chat_id": 4242, "message_id": 10, "file_unique_id": "UNIQ1",
            "kind": "document", "file_name": "note.pdf", "file_size": 14}
    r = _post(new_client(), "/api/bot-link/ingest", body)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["name"] == "note.pdf" and j["in_telegram"] and not j["duplicate"]
    # در لیست فایل‌های سایت دیده می‌شود
    lst = user_a.get("/api/files").json()["files"]
    assert [f["name"] for f in lst] == ["note.pdf"] and lst[0]["category"] == "telegram"
    # فایل‌آیدی و هش ذخیره شده
    from app.core import db as dbm
    from app.files.models import FileRecord
    db = dbm.SessionLocal()
    try:
        rec = db.get(FileRecord, j["id"])
        assert rec.storage_backend == "telegram" and rec.telegram_file_id == "FWD_FILE_ID"
        assert rec.sha256 == _hl.sha256(FakeTG.data).hexdigest() and rec.telegram_message_id == 555
    finally:
        db.close()
    # ارسال دوباره‌ی همان فایل تکراری ثبت نمی‌شود
    r2 = _post(new_client(), "/api/bot-link/ingest", body)
    assert r2.status_code == 201 and r2.json()["duplicate"] and r2.json()["id"] == j["id"]
    assert len(user_a.get("/api/files").json()["files"]) == 1
    # file-ref و list برای /get و /files
    ref = _post(new_client(), "/api/bot-link/file-ref", {"telegram_user_id": 4242, "id": j["id"]})
    assert ref.json() == {"file_id": "FWD_FILE_ID", "name": "note.pdf"}
    assert _post(new_client(), "/api/bot-link/files", {"telegram_user_id": 4242}).json()["files"][0]["id"] == j["id"]


def test_ingest_limits_and_isolation(user_a, user_b, new_client, secret, fake_tg, monkeypatch):
    _link(user_a, new_client, 1001)
    big = {"telegram_user_id": 1001, "chat_id": 1, "message_id": 1, "file_unique_id": "B", "file_size": 50 * 1024 * 1024}
    assert _post(new_client(), "/api/bot-link/ingest", big).status_code == 413
    # فایل کاربر A برای تلگرام B قابل دریافت نیست
    ok = {"telegram_user_id": 1001, "chat_id": 1, "message_id": 1, "file_unique_id": "UNIQ1", "file_size": 14}
    fid = _post(new_client(), "/api/bot-link/ingest", ok).json()["id"]
    _link(user_b, new_client, 2002)
    assert _post(new_client(), "/api/bot-link/file-ref", {"telegram_user_id": 2002, "id": fid}).status_code == 404


def test_ingest_cleans_forwarded_copy_when_real_size_too_big(user_a, new_client, secret, fake_tg, monkeypatch):
    _link(user_a, new_client)
    monkeypatch.setattr(FakeTG, "data", b"x" * (21 * 1024 * 1024))
    r = _post(new_client(), "/api/bot-link/ingest", {"telegram_user_id": 4242, "chat_id": 1, "message_id": 1,
                                                   "file_unique_id": "Z", "file_size": 0})
    assert r.status_code == 413 and FakeTG.deleted == [555]


# ───────────── تشخیص و پاک‌سازی (بازنویسی اتصال) ─────────────
def test_rejected_heartbeat_carries_reason_and_owner_sees_it(owner, new_client, secret):
    service._last_auth_fail_write = 0.0  # throttle را برای تست آزاد می‌کنیم
    h = _hdr("POST", "/api/bot-link/heartbeat", secret="x" * 32)
    r = new_client().post("/api/bot-link/heartbeat", csrf=False, json={}, headers=h)
    assert r.status_code == 401 and r.headers["x-bot-link-code"] == "bad_signature"
    assert r.headers["x-bot-link-server-time"].isdigit()
    st = owner.get("/api/admin/bot-link/status").json()
    assert st["auth_failure"]["code"] == "bad_signature" and st["fingerprint"] == protocol.fingerprint(SECRET)
    assert any("رد می‌شود" in x["text"] and st["fingerprint"] in x["text"] for x in st["hints"])


def test_clock_skew_and_missing_headers_codes(new_client, secret):
    service._last_auth_fail_write = 0.0
    c = new_client()
    r = c.post("/api/bot-link/heartbeat", csrf=False, json={}, headers=_hdr("POST", "/api/bot-link/heartbeat", ts=int(time.time()) - 3600))
    assert r.status_code == 401 and r.headers["x-bot-link-code"] == "clock_skew"
    r = c.post("/api/bot-link/heartbeat", csrf=False, json={})
    assert r.status_code == 401 and r.headers["x-bot-link-code"] == "missing_headers"


def test_missing_secret_is_503_with_code(new_client, monkeypatch):
    monkeypatch.delenv("BOT_LINK_SECRET", raising=False)
    r = new_client().post("/api/bot-link/heartbeat", csrf=False, json={}, headers=_hdr("POST", "/api/bot-link/heartbeat"))
    assert r.status_code == 503 and r.headers["x-bot-link-code"] == "no_secret"


def test_secret_pasted_with_quotes_and_newline_still_works(new_client, monkeypatch):
    """کپی از پنل هاست معمولاً گیومه/خط جدید اضافه می‌کند؛ قبلاً همین باعث ۴۰۱ همیشگی بود."""
    monkeypatch.setenv("BOT_LINK_SECRET", '  "%s"\n' % SECRET)
    r = new_client().post("/api/bot-link/heartbeat", csrf=False, json={}, headers=_hdr("POST", "/api/bot-link/heartbeat"))
    assert r.status_code == 200


def test_bot_url_without_scheme_is_normalized_and_bad_url_is_reported(owner, monkeypatch, secret):
    from app.core.config import get_settings
    monkeypatch.setenv("BOT_PUBLIC_URL", "bot.example.com/")
    assert get_settings().bot_public_url == "https://bot.example.com"
    monkeypatch.setenv("BOT_PUBLIC_URL", "ftp://bot.example.com")
    assert get_settings().bot_public_url == "" and get_settings().config_errors
    st = owner.get("/api/admin/bot-link/status").json()
    assert any(x["level"] == "error" and "BOT_PUBLIC_URL" in x["text"] for x in st["hints"])


def test_failed_cycle_stores_reason_code_for_the_panel(owner, monkeypatch, secret):
    monkeypatch.setenv("BOT_PUBLIC_URL", "https://bot.example.com")

    class R:
        status_code = 401
        headers = {"x-bot-link-code": "clock_skew"}

        def json(self): return {}

    monkeypatch.setattr(service, "_get", lambda url, headers=None, timeout=60.0: R())
    res = service.run_cycle(attempts=1, delay=0)
    assert res["bot"]["error"] == "clock_skew"
    st = owner.get("/api/admin/bot-link/status").json()
    assert not st["site_to_bot"]["alive"] and any("سایت به ربات نمی‌رسد" in x["text"] for x in st["hints"])
