"""منطق خالص (فقط کتابخانهٔ استاندارد) اتصال سایت ↔ ربات: پاک‌سازی ورودی، امضا، کد دلیل خطا و راهنمای عیب‌یابی.

عمداً به FastAPI/SQLAlchemy وابسته نیست تا جداگانه تست‌پذیر باشد. نسخهٔ سمت ربات (bot/bot_link.py) همین قرارداد را
پیاده می‌کند؛ ربات باید مستقل از پوشهٔ app دیپلوی شود.
"""
from __future__ import annotations

import hashlib
import hmac
import socket
import ssl
import time
import urllib.error
from datetime import datetime, timezone
from urllib.parse import urlparse

MAX_SKEW_SECONDS = 180
HDR_TS = "x-bot-link-ts"
HDR_SIG = "x-bot-link-sig"
HDR_CODE = "X-Bot-Link-Code"        # کد دلیل رد شدن؛ نشان می‌دهد پاسخ از خود برنامه است نه یک پروکسی
HDR_TIME = "X-Bot-Link-Server-Time"

EXPLAIN = {
    "bad_signature": "کلید BOT_LINK_SECRET دو طرف یکی نیست",
    "clock_skew": "ساعت دو سرور بیش از ۳ دقیقه اختلاف دارد",
    "missing_headers": "امضا همراه درخواست نبود (پروکسی هدرها را حذف می‌کند؟)",
    "no_secret": "BOT_LINK_SECRET تنظیم نشده یا کوتاه‌تر از ۲۴ کاراکتر است",
    "dns": "آدرس پیدا نشد (DNS)؛ آدرس را بررسی کنید",
    "timeout": "در مهلت مقرر پاسخ نداد (شاید میزبان در حال بیدار شدن است)",
    "ssl": "خطای گواهی SSL",
    "refused": "اتصال رد شد (پورت/آدرس اشتباه یا سرویس خاموش است)",
    "reset": "اتصال از طرف مقابل قطع شد",
    "redirect_offsite": "به آدرس دیگری هدایت می‌شود؛ آدرس را همان مقصد نهایی بگذارید",
    "redirect_loop": "هدایت (redirect) بی‌پایان",
    "bad_url": "آدرس نامعتبر است",
    "http_401": "پذیرفته نشد (کلید/ساعت یا رمز حفاظتی هاست)",
    "http_403": "توسط فایروال/هاست مسدود شد (۴۰۳)",
    "http_404": "مسیر پیدا نشد؛ آدرس اشتباه است یا نسخهٔ طرف مقابل قدیمی است",
    "http_405": "روش درخواست پذیرفته نشد (معمولاً http با هدایت به https)",
    "http_502": "سرویس هنوز بالا نیامده",
    "http_503": "سرویس در حال بیدار شدن است",
    "http_504": "در مهلت مقرر پاسخ نداد",
}


def explain(code: str | None) -> str:
    code = code or ""
    if code in EXPLAIN:
        return EXPLAIN[code]
    if code.startswith("http_5"):
        return f"خطای سرور ({code[5:]})"
    return code or "نامشخص"


class ConfigError(ValueError):
    pass


# ───────────── پاک‌سازی ورودی ─────────────
def clean_secret(v: str | None) -> str:
    """فاصله/خط جدید و گیومهٔ دور مقدار را برمی‌دارد (کپی/پیست در پنل هاست معمولاً اینها را اضافه می‌کند)."""
    v = (v or "").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    return v


def clean_url(v: str | None, what: str = "URL") -> str:
    """آدرس تمیز بدون / آخر، query و fragment؛ اگر http(s):// نداشت https اضافه می‌شود."""
    v = clean_secret(v)
    if not v:
        return ""
    if "://" not in v:
        v = "https://" + v
    p = urlparse(v)
    if p.scheme not in ("http", "https") or not p.netloc or " " in p.netloc:
        raise ConfigError(f"{what} نامعتبر است: باید مثل https://example.com باشد")
    return f"{p.scheme}://{p.netloc}{p.path.rstrip('/')}"


def fingerprint(secret: str) -> str:
    """اثر انگشت کوتاه کلید برای مقایسهٔ دو طرف بدون لو دادن کلید."""
    return hashlib.sha256(("botlink:" + secret).encode()).hexdigest()[:8]


# ───────────── امضا ─────────────
def sign(secret: str, ts: str, method: str, path: str) -> str:
    return hmac.new(secret.encode(), f"{ts}:{method.upper()}:{path}".encode(), hashlib.sha256).hexdigest()


def verify_detail(secret: str, ts: str, sig: str, method: str, path: str, now: float | None = None) -> tuple[bool, str]:
    """(ok, code) — code یکی از: no_secret / missing_headers / clock_skew / bad_signature."""
    if not secret:
        return False, "no_secret"
    if not ts or not sig:
        return False, "missing_headers"
    try:
        skew = abs((now if now is not None else time.time()) - int(ts))
    except ValueError:
        return False, "missing_headers"
    if skew > MAX_SKEW_SECONDS:
        return False, "clock_skew"
    if not hmac.compare_digest(sign(secret, ts, method, path), sig):
        return False, "bad_signature"
    return True, ""


def verify(secret: str, ts: str, sig: str, method: str, path: str, now: float | None = None) -> bool:
    return verify_detail(secret, ts, sig, method, path, now)[0]


def signed_headers(secret: str, method: str, url: str) -> dict:
    ts = str(int(time.time()))
    return {"X-Bot-Link-Ts": ts, "X-Bot-Link-Sig": sign(secret, ts, method, urlparse(url).path or "/")}


# ───────────── دسته‌بندی خطا ─────────────
def classify(exc: BaseException) -> str:
    """فقط یک کد کوتاه؛ متن خطا ممکن است شامل URL/توکن باشد و هرگز ذخیره/لاگ نمی‌شود."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"http_{exc.code}"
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
    return type(exc).__name__


def same_site(a: str, b: str) -> bool:
    ha, hb = (urlparse(a).hostname or "").lower(), (urlparse(b).hostname or "").lower()

    def strip(h):
        return h[4:] if h.startswith("www.") else h

    return bool(ha) and strip(ha) == strip(hb)


# ───────────── راهنمای عیب‌یابی برای پنل مالک ─────────────
def diagnose(cfg: dict, st: dict, now: float) -> list[dict]:
    """فهرست پیام‌های «چرا وصل نیست» از روی تنظیمات و آخرین وضعیت ثبت‌شده. cfg/st فقط دادهٔ ساده‌اند."""
    out: list[dict] = []

    def add(level, text):
        out.append({"level": level, "text": text})

    def age(key):
        v = st.get(key)
        if not v:
            return None
        try:
            dt = datetime.fromisoformat(v)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return now - dt.timestamp()
        except ValueError:
            return None

    window = cfg["interval"] * 3
    for msg in cfg.get("config_errors", []):
        add("error", msg)
    if not cfg["enabled"]:
        add("warn", "BOT_LINK_ENABLED خاموش است؛ سایت خودش به ربات درخواست نمی‌زند (پذیرش heartbeat ربات همچنان فعال است).")
    if not cfg["secret_ok"]:
        add("error", "BOT_LINK_SECRET روی سایت تنظیم نشده یا کوتاه‌تر از ۲۴ کاراکتر است؛ همهٔ درخواست‌های ربات ۵۰۳ می‌گیرند. "
                     "بعد از تنظیم، سرویس را Restart/Deploy کنید (Render متغیر جدید را فقط با دیپلوی مجدد می‌خواند).")
    bot_age, fail_age = age("bot_last_seen"), age("last_auth_failure_at")
    fail = st.get("last_auth_failure") or {}
    if cfg["secret_ok"]:
        if bot_age is None and (fail_age is None or fail_age > window):
            add("error", "ربات تا حالا هیچ heartbeatی نفرستاده و هیچ تماس ردشده‌ای هم ثبت نشده؛ یعنی درخواست اصلاً به سایت نرسیده. "
                         "ربات اجرا است؟ SITE_URL درست است؟ لاگ ربات یا دستور /status در تلگرام دلیل دقیق را نشان می‌دهد.")
        if (bot_age is None or bot_age > window) and fail_age is not None and fail_age <= window:
            add("error", f"ربات تماس می‌گیرد ولی رد می‌شود: {explain(fail.get('code'))}. "
                         f"اثر انگشت کلید این سایت «{cfg['fingerprint']}» است؛ باید با اثر انگشت لاگ ربات (یا /status) یکی باشد.")
        elif bot_age is not None and bot_age > window:
            add("warn", f"آخرین heartbeat ربات {int(bot_age // 60)} دقیقه پیش بوده؛ ربات خاموش/خواب است یا به سایت نمی‌رسد.")
    leg = st.get("site_to_bot") or {}
    if not cfg["bot_url"]:
        add("info", "BOT_PUBLIC_URL خالی است؛ فقط جهت ربات → سایت کار می‌کند. اگر ربات آدرس عمومی ندارد (مثل cPanel) همین طبیعی است.")
    elif leg and not leg.get("ok"):
        add("error", f"سایت به ربات نمی‌رسد: {explain(leg.get('error') or 'http_%s' % leg.get('status'))}.")
    tg = st.get("telegram") or {}
    if not cfg["token"]:
        add("info", "TELEGRAM_BOT_TOKEN روی سایت تنظیم نیست؛ بررسی Telegram Bot API انجام نمی‌شود.")
    elif tg and not tg.get("ok"):
        why = "توکن نامعتبر است (۴۰۱)" if tg.get("status") == 401 else explain(tg.get("error") or f"http_{tg.get('status')}")
        add("error", f"اتصال سایت به Telegram ناموفق: {why}.")
    return out
