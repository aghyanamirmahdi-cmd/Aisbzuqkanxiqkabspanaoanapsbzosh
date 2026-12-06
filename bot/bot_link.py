# -*- coding: utf-8 -*-
"""اتصال دوطرفهٔ ربات ↔ سایت (فقط کتابخانهٔ استاندارد؛ سازگار با پایتون ۳.۸+ و cPanel).

* ربات هر BOT_LINK_INTERVAL_SECONDS ثانیه به سایت درخواست می‌زند (/health و /api/bot-link/heartbeat)
  تا سرویس سایت نخوابد؛ اگر سایت خواب بود، با تلاش مجدد بیدارش می‌کند.
* ربات یک سرور HTTP کوچک دارد (/health و /ping)؛ سایت هر چند دقیقه آن را صدا می‌زند تا میزبان ربات هم نخوابد.
* مقدارهای محیطی پاک‌سازی می‌شوند (فاصله/خط جدید/گیومه اضافه، نبودن http(s)://) و هر شکست با «کد دلیل»
  مشخص در لاگ و /status می‌آید؛ دیگر فقط یک خطای مبهم نیست.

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
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin, urlparse

log = logging.getLogger("bot_link")
VERSION = "2.0"
MAX_SKEW = 180
USER_AGENT = "platform-bot-link/2.0"  # UA پیش‌فرض urllib توسط بعضی WAFها (Cloudflare/ModSecurity) رد می‌شود
HDR_CODE = "X-Bot-Link-Code"          # کد دلیل رد شدن؛ نشان می‌دهد پاسخ از خود برنامه است نه یک پروکسی
HDR_TIME = "X-Bot-Link-Server-Time"

EXPLAIN = {
    "bad_signature": "کلید BOT_LINK_SECRET ربات با سایت یکی نیست (مقدار هر دو طرف را دوباره، بدون فاصله/گیومه، کپی کنید)",
    "clock_skew": "ساعت سرور ربات با سایت بیش از ۳ دقیقه اختلاف دارد",
    "missing_headers": "امضا همراه درخواست نبود (پروکسی هدرها را حذف می‌کند؟)",
    "no_secret": "BOT_LINK_SECRET روی سایت تنظیم نشده یا کوتاه‌تر از ۲۴ کاراکتر است",
    "dns": "آدرس سایت پیدا نشد (DNS)؛ SITE_URL را بررسی کنید",
    "timeout": "سایت در مهلت مقرر پاسخ نداد (شاید در حال بیدار شدن است)",
    "ssl": "خطای گواهی SSL هنگام اتصال به سایت",
    "refused": "اتصال رد شد (پورت/آدرس اشتباه یا سرویس خاموش است)",
    "reset": "اتصال از سمت سایت قطع شد",
    "redirect_offsite": "سایت به آدرس دیگری هدایت می‌کند؛ SITE_URL را همان آدرس نهایی بگذارید",
    "redirect_loop": "هدایت (redirect) بی‌پایان؛ SITE_URL را بررسی کنید",
    "http_401": "سایت امضا را نپذیرفت (کلید یا ساعت)",
    "http_403": "درخواست توسط فایروال/هاست مسدود شد (۴۰۳)",
    "http_404": "مسیر /api/bot-link روی این آدرس نیست؛ SITE_URL اشتباه است یا سایت نسخهٔ قدیمی دارد",
    "http_405": "روش درخواست پذیرفته نشد؛ احتمالاً SITE_URL با http است و به https هدایت می‌شود",
    "http_502": "سایت هنوز بالا نیامده است",
    "http_503": "سایت در حال بیدار شدن است",
    "http_504": "سایت در مهلت مقرر پاسخ نداد",
    "bad_url": "SITE_URL نامعتبر است",
}


def explain(code):
    code = code or ""
    if code in EXPLAIN:
        return EXPLAIN[code]
    if code.startswith("http_5"):
        return "خطای سرور سایت (%s)" % code[5:]
    return code or "نامشخص"


class ConfigError(ValueError):
    pass


# ───────────── پاک‌سازی ورودی ─────────────
def clean_secret(v):
    """فاصله/خط جدید و گیومهٔ دور مقدار را برمی‌دارد (کپی/پیست در پنل هاست معمولاً اینها را اضافه می‌کند)."""
    v = (v or "").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    return v


def clean_url(v, what="SITE_URL"):
    v = clean_secret(v)
    if not v:
        return ""
    if "://" not in v:
        v = "https://" + v
    p = urlparse(v)
    if p.scheme not in ("http", "https") or not p.netloc or " " in p.netloc:
        raise ConfigError("%s نامعتبر است: باید مثل https://example.com باشد" % what)
    return "%s://%s%s" % (p.scheme, p.netloc, p.path.rstrip("/"))


def fingerprint(secret):
    """اثر انگشت کوتاه کلید برای مقایسهٔ دو طرف بدون لو دادن کلید (پنل مالک همین را نشان می‌دهد)."""
    return hashlib.sha256(("botlink:" + secret).encode()).hexdigest()[:8]


def load_env(env=None):
    env = os.environ if env is None else env
    site = clean_url(env.get("SITE_URL", ""), "SITE_URL")
    secret = clean_secret(env.get("BOT_LINK_SECRET", ""))
    if not site:
        raise ConfigError("SITE_URL تنظیم نشده است (مثل https://myplatform.onrender.com)")
    if len(secret) < 24:
        raise ConfigError("BOT_LINK_SECRET تنظیم نشده یا کوتاه‌تر از ۲۴ کاراکتر است")
    try:
        interval = int(clean_secret(env.get("BOT_LINK_INTERVAL_SECONDS", "")) or 240)
    except ValueError:
        interval = 240
    port = clean_secret(env.get("BOT_LINK_LISTEN_PORT", "")) or clean_secret(env.get("PORT", "")) or None
    return {"site": site, "secret": secret, "name": clean_secret(env.get("BOT_NAME", "")) or "bot",
            "interval": interval, "port": port}


# ───────────── امضا ─────────────
def _sign(secret, ts, method, path):
    return hmac.new(secret.encode(), "{}:{}:{}".format(ts, method.upper(), path).encode(), hashlib.sha256).hexdigest()


def _verify_detail(secret, ts, sig, method, path):
    """(ok, code) — code یکی از: missing_headers / clock_skew / bad_signature."""
    if not ts or not sig:
        return False, "missing_headers"
    try:
        if abs(time.time() - int(ts)) > MAX_SKEW:
            return False, "clock_skew"
    except (TypeError, ValueError):
        return False, "missing_headers"
    if not hmac.compare_digest(_sign(secret, ts, method, path), sig):
        return False, "bad_signature"
    return True, ""


def _verify(secret, ts, sig, method, path):
    return _verify_detail(secret, ts, sig, method, path)[0]


# ───────────── کلاینت سایت ─────────────
Reply = namedtuple("Reply", "status data headers error")


def _classify(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return "http_%d" % exc.code
    reason = getattr(exc, "reason", exc)
    for cand in (reason, exc):
        if isinstance(cand, socket.gaierror):
            return "dns"
        if isinstance(cand, (socket.timeout, TimeoutError)):
            return "timeout"
        if isinstance(cand, ssl.SSLError):
            return "ssl"
        if isinstance(cand, ConnectionRefusedError):
            return "refused"
        if isinstance(cand, ConnectionResetError):
            return "reset"
    if isinstance(exc, ValueError):
        return "bad_url"
    return type(exc).__name__  # فقط نام خطا؛ متن آن ممکن است شامل URL باشد


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # urllib روی 301/302 بدنهٔ POST را دور می‌اندازد و GET می‌زند؛ خودمان دنبال می‌کنیم
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _json(raw):
    try:
        v = json.loads((raw or b"").decode() or "{}")
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _same_site(a, b):
    ha, hb = (urlparse(a).hostname or "").lower(), (urlparse(b).hostname or "").lower()
    strip = lambda h: h[4:] if h.startswith("www.") else h
    return bool(ha) and strip(ha) == strip(hb)


class SiteClient(object):
    """درخواست (امضاشده) به سایت: redirect را با حفظ متد و بدنه و امضای تازه دنبال می‌کند و کد دلیل شکست را می‌دهد."""

    def __init__(self, site, secret):
        self.site, self.secret = site.rstrip("/"), secret
        self._notified = False

    def request(self, method, path, body=None, signed=True, timeout=70):
        url = self.site + path
        for _hop in range(4):
            headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            if signed:
                ts = str(int(time.time()))
                headers["X-Bot-Link-Ts"] = ts
                headers["X-Bot-Link-Sig"] = _sign(self.secret, ts, method, urlparse(url).path)
            try:
                req = urllib.request.Request(url, data=data, method=method, headers=headers)
                with _OPENER.open(req, timeout=timeout) as r:
                    self._adopt(url, path)
                    return Reply(r.status, _json(r.read()), {k.lower(): v for k, v in r.headers.items()}, "")
            except urllib.error.HTTPError as e:
                hdrs = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
                if e.code in (301, 302, 303, 307, 308) and hdrs.get("location"):
                    nxt = urljoin(url, hdrs["location"])
                    if not _same_site(url, nxt) or (url.startswith("https://") and nxt.startswith("http://")):
                        return Reply(e.code, {}, hdrs, "redirect_offsite")
                    url = nxt
                    continue
                try:
                    raw = e.read()
                except Exception:
                    raw = b""
                return Reply(e.code, _json(raw), hdrs, "http_%d" % e.code)
            except Exception as e:  # noqa: BLE001
                return Reply(0, {}, {}, _classify(e))
        return Reply(0, {}, {}, "redirect_loop")

    def _adopt(self, final_url, path):
        """اگر سایت به آدرس دیگری (مثلاً https) هدایت کرد، از این به بعد مستقیم همان را صدا بزن."""
        if final_url.endswith(path):
            base = final_url[: len(final_url) - len(path)].rstrip("/")
            if base and base != self.site:
                if not self._notified:
                    log.warning("SITE_URL به %s هدایت می‌شود؛ از این به بعد همان استفاده می‌شود. (در تنظیمات هم اصلاحش کنید)", base)
                    self._notified = True
                self.site = base


# ───────────── اتصال دوطرفه ─────────────
class BotLink(object):
    def __init__(self, site_url, secret, name="bot", interval=240, listen_port=None):
        secret = clean_secret(secret)
        if len(secret) < 24:
            raise ValueError("BOT_LINK_SECRET must be at least 24 characters")
        self.client = SiteClient(clean_url(site_url), secret)
        self.secret = secret
        self.name = name
        self.interval = max(60, int(interval))
        self.listen_port = listen_port
        self.stop = threading.Event()
        self.status = {"site_ok": False, "site_last_ok": None, "site_error": "", "site_error_text": "",
                       "site_pinged_us": None, "fingerprint": fingerprint(secret)}

    @property
    def site(self):
        return self.client.site

    def _sleep(self, i):
        self.stop.wait(min(60, 10 * (i + 1)))

    def ping_site(self, attempts=4):
        """سایت را بیدار می‌کند (/health) و سپس heartbeat امضاشده می‌فرستد. خروجی: True/False؛ دلیل در self.status."""
        code = ""
        for i in range(attempts):
            wake = self.client.request("GET", "/health", signed=False)
            if not (200 <= wake.status < 300):
                code = wake.error or "http_%d" % wake.status  # ۵xx/timeout هنگام بیدار شدن عادی است؛ دوباره تلاش می‌کنیم
                self._sleep(i)
                continue
            hb = self.client.request("POST", "/api/bot-link/heartbeat", {"name": self.name, "version": VERSION})
            if 200 <= hb.status < 300:
                if self.status.get("site_error"):
                    log.info("اتصال به سایت برقرار شد")
                self.status.update(site_ok=True, site_last_ok=int(time.time()), site_error="", site_error_text="")
                return True
            code = hb.headers.get(HDR_CODE.lower()) or hb.error or "http_%d" % hb.status
            ours = HDR_CODE.lower() in hb.headers
            if code == "clock_skew" and hb.headers.get(HDR_TIME.lower(), "").isdigit():
                code_text = "%s (اختلاف %d ثانیه)" % (explain(code), int(time.time()) - int(hb.headers[HDR_TIME.lower()]))
            else:
                code_text = None
            if hb.status == 401 or (hb.status == 503 and ours):
                self.status.update(site_ok=False, site_error=code, site_error_text=code_text or explain(code))
                log.warning("heartbeat رد شد [%s]: %s", code, code_text or explain(code))
                return False  # کلید/ساعت اشتباه است؛ تکرار فایده ندارد
            self._sleep(i)
        self.status.update(site_ok=False, site_error=code or "failed", site_error_text=explain(code))
        log.warning("اتصال به سایت ناموفق [%s]: %s", code, explain(code))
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
            def _send(self, code, text, extra=None):
                body = text.encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlparse(self.path).path
                if path in ("/", "/health"):  # بدون احراز هویت؛ برای مانیتورهای خارجی هم مناسب است
                    return self._send(200, "ok")
                if path == "/ping":
                    ok, why = _verify_detail(link.secret, self.headers.get("X-Bot-Link-Ts"),
                                             self.headers.get("X-Bot-Link-Sig"), "GET", path)
                    if ok:
                        link.status["site_pinged_us"] = int(time.time())
                        return self._send(200, "ok")
                    return self._send(401, "bad signature", {HDR_CODE: why, HDR_TIME: str(int(time.time()))})
                self._send(404, "not found")

            do_HEAD = do_GET

            def log_message(self, *a):
                pass
        return H

    def start(self):
        threading.Thread(target=self._loop, name="bot-link", daemon=True).start()
        if self.listen_port:
            try:
                srv = ThreadingHTTPServer(("0.0.0.0", int(self.listen_port)), self._make_handler())
                threading.Thread(target=srv.serve_forever, name="bot-link-http", daemon=True).start()
                log.info("bot-link http on :%s", self.listen_port)
            except (OSError, ValueError) as e:  # پورت اشغال/نامعتبر نباید کل ربات را بکشد
                log.error("سرور /ping بالا نیامد (%s)؛ فقط جهت ربات → سایت کار می‌کند", type(e).__name__)
        return self


def start_from_env():
    try:
        cfg = load_env()
    except ConfigError as e:
        log.error("bot-link غیرفعال است: %s", e)
        return None
    link = BotLink(cfg["site"], cfg["secret"], cfg["name"], cfg["interval"], cfg["port"])
    log.info("bot-link: site=%s name=%s interval=%ss secret-fingerprint=%s (باید با پنل مالک یکی باشد)",
             urlparse(cfg["site"]).netloc, cfg["name"], link.interval, link.status["fingerprint"])
    return link.start()
