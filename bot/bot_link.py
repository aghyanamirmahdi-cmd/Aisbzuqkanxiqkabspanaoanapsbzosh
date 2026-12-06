# -*- coding: utf-8 -*-
"""اتصال دوطرفهٔ ربات ↔ سایت (فقط کتابخانهٔ استاندارد؛ سازگار با پایتون ۳.۸+ و cPanel).

* ربات هر BOT_LINK_INTERVAL_SECONDS ثانیه به سایت درخواست می‌زند (/health و /api/bot-link/heartbeat)
  تا سرویس سایت نخوابد؛ اگر سایت خواب بود، با تلاش مجدد بیدارش می‌کند.
* ربات یک سرور HTTP کوچک دارد (/health و /ping)؛ سایت هر چند دقیقه آن را صدا می‌زند تا میزبان ربات هم نخوابد.

استفاده داخل ربات موجود (یک خط، thread پس‌زمینه):
    from bot_link import start_from_env
    start_from_env()          # قبل از اجرای polling/webhook ربات

متغیرهای محیطی:
    SITE_URL                   آدرس سایت، مثل https://myplatform.onrender.com   (الزامی)
    BOT_LINK_SECRET            همان مقدار روی سرور سایت؛ حداقل ۲۴ کاراکتر           (الزامی)
    BOT_NAME                   نام نمایشی ربات (اختیاری)
    BOT_LINK_INTERVAL_SECONDS  پیش‌فرض 240 (کمتر از ۱۴ دقیقه باشد؛ Render بعد از ۱۵ دقیقه می‌خواباند)
    BOT_LINK_LISTEN_PORT       پورت سرور کوچک ربات؛ پیش‌فرض مقدار PORT. اگر خالی باشد سرور اجرا نمی‌شود
"""
import hashlib
import hmac
import json
import logging
import os
import random
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

log = logging.getLogger("bot_link")
VERSION = "1.0"
MAX_SKEW = 180


def _sign(secret, ts, method, path):
    return hmac.new(secret.encode(), "{}:{}:{}".format(ts, method.upper(), path).encode(), hashlib.sha256).hexdigest()


def _verify(secret, ts, sig, method, path):
    try:
        if abs(time.time() - int(ts)) > MAX_SKEW:
            return False
    except (TypeError, ValueError):
        return False
    return bool(sig) and hmac.compare_digest(_sign(secret, ts, method, path), sig)


class BotLink(object):
    def __init__(self, site_url, secret, name="bot", interval=240, listen_port=None):
        if len(secret or "") < 24:
            raise ValueError("BOT_LINK_SECRET must be at least 24 characters")
        self.site = site_url.rstrip("/")
        self.secret = secret
        self.name = name
        self.interval = max(60, int(interval))
        self.listen_port = listen_port
        self.stop = threading.Event()
        self.status = {"site_ok": False, "site_last_ok": None, "site_error": "", "site_pinged_us": None}

    # ── درخواست به سایت ──
    def _request(self, method, path, body=None, signed=False, timeout=70):
        url = self.site + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if signed:
            ts = str(int(time.time()))
            req.add_header("X-Bot-Link-Ts", ts)
            req.add_header("X-Bot-Link-Sig", _sign(self.secret, ts, method, urlparse(url).path))
        with urllib.request.urlopen(req, timeout=timeout) as r:  # timeout بلند: بیدار شدن سایت ~۵۰ ثانیه
            return r.status

    def ping_site(self, attempts=4):
        """سایت را بیدار می‌کند (/health) و سپس heartbeat امضاشده می‌فرستد."""
        err = ""
        for i in range(attempts):
            try:
                self._request("GET", "/health")
                code = self._request("POST", "/api/bot-link/heartbeat",
                                     {"name": self.name, "version": VERSION}, signed=True)
                if 200 <= code < 300:
                    self.status.update(site_ok=True, site_last_ok=int(time.time()), site_error="")
                    return True
            except urllib.error.HTTPError as e:
                err = "HTTP {}".format(e.code)
                if e.code in (401, 503):  # امضا/کلید اشتباه؛ تکرار فایده ندارد
                    break
            except Exception as e:  # فقط نام خطا، بدون جزئیات
                err = type(e).__name__
            time.sleep(min(60, 10 * (i + 1)))
        self.status.update(site_ok=False, site_error=err or "failed")
        log.warning("site ping failed: %s", err)
        return False

    def _loop(self):
        while not self.stop.is_set():
            try:
                self.ping_site()
            except Exception:
                log.exception("bot-link loop")
            self.stop.wait(self.interval * random.uniform(0.9, 1.1))

    # ── سرور کوچک برای صدا زدن توسط سایت ──
    def _make_handler(link):
        class H(BaseHTTPRequestHandler):
            def _send(self, code, text):
                body = text.encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlparse(self.path).path
                if path in ("/", "/health"):  # بدون احراز هویت؛ برای مانیتورهای خارجی هم مناسب است
                    return self._send(200, "ok")
                if path == "/ping":
                    if _verify(link.secret, self.headers.get("X-Bot-Link-Ts"), self.headers.get("X-Bot-Link-Sig"), "GET", path):
                        link.status["site_pinged_us"] = int(time.time())
                        return self._send(200, "ok")
                    return self._send(401, "bad signature")
                self._send(404, "not found")

            do_HEAD = do_GET

            def log_message(self, *a):
                pass
        return H

    def start(self):
        threading.Thread(target=self._loop, name="bot-link", daemon=True).start()
        if self.listen_port:
            srv = ThreadingHTTPServer(("0.0.0.0", int(self.listen_port)), self._make_handler())
            threading.Thread(target=srv.serve_forever, name="bot-link-http", daemon=True).start()
            log.info("bot-link http on :%s", self.listen_port)
        return self


def start_from_env():
    site, secret = os.environ.get("SITE_URL", ""), os.environ.get("BOT_LINK_SECRET", "")
    if not site or not secret:
        log.warning("bot-link disabled: SITE_URL / BOT_LINK_SECRET not set")
        return None
    port = os.environ.get("BOT_LINK_LISTEN_PORT") or os.environ.get("PORT")
    return BotLink(site, secret, os.environ.get("BOT_NAME", "bot"),
                   int(os.environ.get("BOT_LINK_INTERVAL_SECONDS", "240")), port).start()
