"""تست سمت ربات (فقط کتابخانهٔ استاندارد؛ روی سوکت واقعی). نیازی به نصب fastapi ندارد."""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bot"))
import bot_link  # noqa: E402

SECRET = "k" * 32
HB = "/api/bot-link/heartbeat"


class FakeSite:
    """سایت ساختگی با رفتارهای واقعی: خواب (503)، redirect، رد امضا، اختلاف ساعت."""

    def __init__(self, secret=SECRET, sleeping=0, redirect_to=None, redirect_code=308, skew=False):
        self.secret, self.sleeping, self.redirect_to, self.redirect_code, self.skew = secret, sleeping, redirect_to, redirect_code, skew
        self.calls, self.methods = [], []
        outer = self

        class H(BaseHTTPRequestHandler):
            def _reply(self, code, body=None, headers=None):
                raw = json.dumps(body or {}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self):
                n = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(n)
                outer.calls.append(self.path)
                outer.methods.append(self.command)
                outer.last_ua = self.headers.get("User-Agent")
                if outer.redirect_to:
                    return self._reply(outer.redirect_code, headers={"Location": outer.redirect_to + self.path})
                if self.path == "/health":
                    if outer.sleeping > 0:
                        outer.sleeping -= 1
                        return self._reply(503, headers={})  # مثل پروکسی Render هنگام بیدار شدن: بدون هدر برنامه
                    return self._reply(200, {"status": "ok"})
                if self.path == HB and self.command == "POST":
                    ts, sig = self.headers.get("X-Bot-Link-Ts"), self.headers.get("X-Bot-Link-Sig")
                    if outer.skew:
                        ts = str(int(ts) - 3600)
                    ok, why = bot_link._verify_detail(outer.secret, ts, sig, "POST", HB)
                    if not ok:
                        return self._reply(401, {"detail": "x"}, {bot_link.HDR_CODE: why, bot_link.HDR_TIME: str(int(time.time()))})
                    return self._reply(200, {"ok": True})
                return self._reply(404)

            do_GET = do_POST = _handle

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.url = "http://127.0.0.1:%d" % self.port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


def _link(url, secret=SECRET):
    link = bot_link.BotLink(url, secret, "t", 240)
    link._sleep = lambda i: None  # بدون انتظار واقعی
    return link


def test_clean_inputs():
    assert bot_link.clean_secret('  "abc"\n') == "abc"
    assert bot_link.clean_secret("'x y'") == "x y"
    assert bot_link.clean_url("example.com/") == "https://example.com"
    assert bot_link.clean_url(' "http://a.b/c/" ') == "http://a.b/c"
    try:
        bot_link.clean_url("ftp://a.b")
        raise AssertionError("must reject")
    except bot_link.ConfigError:
        pass


def test_load_env_reports_clear_errors():
    for env in ({}, {"SITE_URL": "x.com"}, {"SITE_URL": "x.com", "BOT_LINK_SECRET": "short"}):
        try:
            bot_link.load_env(env)
            raise AssertionError("must fail")
        except bot_link.ConfigError:
            pass
    cfg = bot_link.load_env({"SITE_URL": " site.com/ ", "BOT_LINK_SECRET": " %s\n" % SECRET, "PORT": "10000",
                             "BOT_LINK_INTERVAL_SECONDS": "abc"})
    assert cfg["site"] == "https://site.com" and cfg["secret"] == SECRET and cfg["port"] == "10000" and cfg["interval"] == 240


def test_heartbeat_ok_and_user_agent():
    s = FakeSite()
    try:
        link = _link(s.url)
        assert link.ping_site() and link.status["site_ok"] and s.calls == ["/health", HB]
        assert s.last_ua.startswith("platform-bot-link")
    finally:
        s.close()


def test_secret_with_whitespace_still_authenticates():
    s = FakeSite()
    try:
        assert _link(s.url, "  %s \n" % SECRET).ping_site()
    finally:
        s.close()


def test_sleeping_site_503_is_retried_not_fatal():
    """۵۰۳ پروکسی هنگام بیدار شدن سایت نباید به‌عنوان «کلید اشتباه» تعبیر و رها شود."""
    s = FakeSite(sleeping=2)
    try:
        link = _link(s.url)
        assert link.ping_site(attempts=4) and s.calls.count("/health") == 3
    finally:
        s.close()


def test_wrong_secret_stops_immediately_with_reason():
    s = FakeSite(secret="z" * 32)
    try:
        link = _link(s.url)
        assert not link.ping_site() and link.status["site_error"] == "bad_signature"
        assert s.calls.count(HB) == 1 and "BOT_LINK_SECRET" in link.status["site_error_text"]
    finally:
        s.close()


def test_clock_skew_is_reported():
    s = FakeSite(skew=True)
    try:
        link = _link(s.url)
        assert not link.ping_site() and link.status["site_error"] == "clock_skew"
        assert "اختلاف" in link.status["site_error_text"]
    finally:
        s.close()


def test_post_survives_redirect_and_site_url_is_adopted():
    """http→https و مشابه: urllib استاندارد POST را به GET تبدیل می‌کرد (405). اکنون متد و امضا حفظ می‌شود."""
    target = FakeSite()
    for code in (301, 302, 307, 308):
        redirector = FakeSite(redirect_to=target.url, redirect_code=code)
        target.calls[:] = []
        target.methods[:] = []
        try:
            link = _link(redirector.url)
            assert link.ping_site(), code
            assert target.methods == ["GET", "POST"] and HB in target.calls, code
            assert link.site == target.url  # دفعهٔ بعد مستقیم
        finally:
            redirector.close()
    target.close()


def test_offsite_redirect_is_refused():
    r = FakeSite(redirect_to="http://localhost:9")  # هاست متفاوت
    try:
        rep = bot_link.SiteClient(r.url, SECRET).request("POST", HB, {})
        assert rep.status == 308 and rep.error == "redirect_offsite"
    finally:
        r.close()


def test_connection_refused_and_dns_codes():
    rep = bot_link.SiteClient("http://127.0.0.1:9", SECRET).request("GET", "/health", signed=False, timeout=3)
    assert rep.status == 0 and rep.error == "refused"
    rep = bot_link.SiteClient("http://no-such-host.invalid", SECRET).request("GET", "/health", signed=False, timeout=5)
    assert rep.status == 0 and rep.error in ("dns", "timeout")


def test_ping_handler_signature_and_codes():
    import urllib.error
    import urllib.request
    link = bot_link.BotLink("http://127.0.0.1:9", SECRET, "t", 240)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), link._make_handler())
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ts = str(int(time.time()))
        ok = urllib.request.Request("http://127.0.0.1:%d/ping" % port,
                                    headers={"X-Bot-Link-Ts": ts, "X-Bot-Link-Sig": bot_link._sign(SECRET, ts, "GET", "/ping")})
        assert urllib.request.urlopen(ok, timeout=5).status == 200 and link.status["site_pinged_us"]
        for hdr, code in (({}, "missing_headers"),
                          ({"X-Bot-Link-Ts": ts, "X-Bot-Link-Sig": "0" * 64}, "bad_signature"),
                          ({"X-Bot-Link-Ts": "1", "X-Bot-Link-Sig": "0" * 64}, "clock_skew")):
            try:
                urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/ping" % port, headers=hdr), timeout=5)
                raise AssertionError("must be 401")
            except urllib.error.HTTPError as e:
                assert e.code == 401 and e.headers[bot_link.HDR_CODE] == code
    finally:
        srv.shutdown()


def test_busy_port_does_not_kill_bot():
    import socket
    with socket.socket() as s0:
        s0.bind(("0.0.0.0", 0))
        s0.listen(1)
        busy = s0.getsockname()[1]
        link = bot_link.BotLink("http://127.0.0.1:9", SECRET, "t", 240, busy)
        link.stop.set()  # حلقه فوراً تمام شود
        link.start()  # نباید exception بدهد


def test_telegram_bot_uses_shared_client_and_explains_failures():
    import telegram_bot
    ok, bad = FakeSite(), FakeSite(secret="z" * 32)
    try:
        for site, expect_code in ((ok, ""), (bad, "bad_signature")):
            bot = telegram_bot.Bot("1:tok", site.url, SECRET)
            sent = []
            bot.say = lambda chat, text, reply_to=None, _s=sent: _s.append(text)
            st, data = bot.site_post(HB, {"name": "x"})
            assert (st == 200) == (expect_code == "") and (data["_code"] or "") == expect_code
            if expect_code:
                assert "BOT_LINK_SECRET" in bot.why(data)
            bot.link = _link(site.url)
            bot.link.ping_site()
            bot.cmd_status({"chat": {"id": 1}, "message_id": 2, "from": {"id": 3}})
            assert sent and "اثر انگشت" in sent[0]
            if expect_code:
                assert "BOT_LINK_SECRET" in sent[0]
    finally:
        ok.close()
        bad.close()


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print("FAIL", name, type(e).__name__, e)
    sys.exit(1 if fails else 0)
