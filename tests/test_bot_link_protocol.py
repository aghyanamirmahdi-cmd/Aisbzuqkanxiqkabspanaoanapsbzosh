"""تست منطق سایت (protocol + بخش شبکهٔ service) روی سوکت واقعی و در برابر ماژول واقعی ربات.

بدون FastAPI/SQLAlchemy قابل اجراست: اگر نصب نباشند، لایهٔ دیتابیس جایگزین سبک می‌شود (فقط برای همین تست).
"""
import os
import sys
import threading
import time
import types
from http.server import ThreadingHTTPServer

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "bot"))

try:  # محیط کامل پروژه
    import sqlalchemy  # noqa: F401
except ImportError:  # محیط حداقلی: ماژول‌های دیتابیس را جایگزین می‌کنیم
    _db = types.ModuleType("app.core.db")
    _db.SessionLocal = lambda: (_ for _ in ()).throw(RuntimeError("no db"))
    _models = types.ModuleType("app.core.models")
    _models.Setting = object
    sys.modules.setdefault("app.core.db", _db)
    sys.modules.setdefault("app.core.models", _models)

import bot_link  # noqa: E402
from app.botlink import protocol, service  # noqa: E402

SECRET = "s" * 32


class Cfg:  # جایگزین Settings
    def __init__(self, bot_url="", secret=SECRET):
        self.bot_public_url, self.bot_link_secret = bot_url, secret


def _bot_server(secret=SECRET):
    link = bot_link.BotLink("http://127.0.0.1:9", secret, "t", 240)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), link._make_handler())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1], link


def test_signing_is_compatible_both_directions():
    for m, p in (("GET", "/ping"), ("POST", "/api/bot-link/heartbeat")):
        assert bot_link._sign(SECRET, "1700000000", m, p) == protocol.sign(SECRET, "1700000000", m, p)
    assert bot_link.fingerprint(SECRET) == protocol.fingerprint(SECRET)
    assert bot_link.clean_url(" A.com/x/ ") == protocol.clean_url(" A.com/x/ ")
    for v in ('"abc"', "  'abc'\n", " abc "):
        assert bot_link.clean_secret(v) == protocol.clean_secret(v) == "abc"


def test_verify_detail_codes():
    now = time.time()
    ts = str(int(now))
    good = protocol.sign(SECRET, ts, "GET", "/p")
    assert protocol.verify_detail(SECRET, ts, good, "GET", "/p") == (True, "")
    assert protocol.verify_detail("", ts, good, "GET", "/p")[1] == "no_secret"
    assert protocol.verify_detail(SECRET, "", good, "GET", "/p")[1] == "missing_headers"
    assert protocol.verify_detail(SECRET, ts, "0" * 64, "GET", "/p")[1] == "bad_signature"
    old = str(int(now) - 3600)
    assert protocol.verify_detail(SECRET, old, protocol.sign(SECRET, old, "GET", "/p"), "GET", "/p")[1] == "clock_skew"
    assert protocol.verify_detail(SECRET, ts, good, "POST", "/p")[1] == "bad_signature"  # به متد گره خورده


def test_site_pings_real_bot_handler_ok():
    srv, url, link = _bot_server()
    try:
        r = service.ping_bot(Cfg(url), attempts=1, delay=0)
        assert r["ok"] and r["status"] == 200 and link.status["site_pinged_us"]
    finally:
        srv.shutdown()


def test_site_reports_reason_when_bot_secret_differs():
    srv, url, _ = _bot_server(secret="z" * 32)
    try:
        r = service.ping_bot(Cfg(url), attempts=1, delay=0)
        assert not r["ok"] and r["status"] == 401 and r["error"] == "bad_signature"
    finally:
        srv.shutdown()


def test_site_follows_redirect_and_resigns_for_new_path():
    """بات پشت یک پیشوند مسیر؛ redirect از /ping به /bot/ping باید با امضای تازه برای مسیر جدید دنبال شود."""
    from http.server import BaseHTTPRequestHandler

    seen = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            if self.path == "/ping":
                self.send_response(301)
                self.send_header("Location", "/bot/ping")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            ok = protocol.verify(SECRET, self.headers.get("X-Bot-Link-Ts"), self.headers.get("X-Bot-Link-Sig"), "GET", self.path)
            self.send_response(200 if ok else 401)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = service.ping_bot(Cfg("http://127.0.0.1:%d" % srv.server_address[1]), attempts=1, delay=0)
        assert r["ok"] and seen == ["/ping", "/bot/ping"]
    finally:
        srv.shutdown()


def test_offsite_redirect_refused_and_loop_detected():
    from http.server import BaseHTTPRequestHandler

    target = {"loc": "http://localhost:9/ping"}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", target["loc"])
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        assert service.ping_bot(Cfg(base), attempts=1, delay=0)["error"] == "redirect_offsite"
        target["loc"] = base + "/ping"  # به خودش
        assert service.ping_bot(Cfg(base), attempts=1, delay=0)["error"] == "redirect_loop"
    finally:
        srv.shutdown()


def test_network_failures_have_codes_and_do_not_leak():
    r = service.ping_bot(Cfg("http://127.0.0.1:9/?token=SECRETVALUE"), attempts=1, delay=0)
    assert not r["ok"] and r["error"] == "refused" and "SECRETVALUE" not in str(r)
    r = service.ping_bot(Cfg("https://no-such-host.invalid"), attempts=1, delay=0)
    assert r["error"] in ("dns", "timeout")


def test_diagnose_messages():
    base = {"enabled": True, "secret_ok": True, "fingerprint": "abcd1234", "bot_url": "", "self_url": "", "token": False,
            "interval": 240, "config_errors": []}
    now = time.time()

    def texts(cfg, st):
        return " | ".join(x["text"] for x in protocol.diagnose({**base, **cfg}, st, now))

    assert "SECRET" in texts({"secret_ok": False}, {})
    assert "هیچ heartbeatی" in texts({}, {})  # هرگز ندیده و تماس ردشده‌ای هم نیست → اصلاً نرسیده
    iso = lambda ago: __import__("datetime").datetime.fromtimestamp(now - ago, __import__("datetime").timezone.utc).isoformat()
    t = texts({}, {"last_auth_failure": {"code": "bad_signature"}, "last_auth_failure_at": iso(30)})
    assert "رد می‌شود" in t and "abcd1234" in t  # می‌رسد ولی کلید فرق دارد
    assert "دقیقه پیش" in texts({}, {"bot_last_seen": iso(3600)})
    assert "BOT_PUBLIC_URL" in texts({}, {"bot_last_seen": iso(10)})
    assert "سایت به ربات نمی‌رسد" in texts({"bot_url": "https://b"}, {"bot_last_seen": iso(10), "site_to_bot": {"ok": False, "error": "refused"}})
    assert "۴۰۱" in texts({"token": True}, {"bot_last_seen": iso(10), "telegram": {"ok": False, "status": 401}})
    assert "ftp" in texts({"config_errors": ["ftp bad"]}, {"bot_last_seen": iso(10)})


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as e:  # noqa: BLE001
                import traceback
                fails += 1
                print("FAIL", name, type(e).__name__, e)
                traceback.print_exc()
    sys.exit(1 if fails else 0)
