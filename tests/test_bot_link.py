import os
import sys
import time

import pytest

from app.botlink import service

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
