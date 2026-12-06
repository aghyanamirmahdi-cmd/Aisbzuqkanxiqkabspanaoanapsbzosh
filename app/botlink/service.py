"""اتصال دوطرفهٔ سایت ↔ ربات.

* ربات هر چند دقیقه به سایت درخواست می‌زند (/health + /api/bot-link/heartbeat) تا سرویس رایگان نخوابد.
* سایت هم هر چند دقیقه به ربات درخواست می‌زند (BOT_PUBLIC_URL/ping) تا میزبان ربات نخوابد،
  اتصال به Telegram Bot API را با getMe می‌سنجد و (اختیاری) آدرس عمومی خودش را هم صدا می‌زند.
* درخواست‌ها با امضای HMAC-SHA256 و زمان (ضد Replay) احراز هویت می‌شوند؛ هیچ توکنی لاگ نمی‌شود.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import random
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from app.core import db as dbm
from app.core.config import get_settings
from app.core.models import Setting

log = logging.getLogger("botlink")

STATE_KEY = "bot_link_state"
MAX_SKEW_SECONDS = 180
HDR_TS = "x-bot-link-ts"
HDR_SIG = "x-bot-link-sig"

_lock = threading.Lock()


# ───────────── امضا ─────────────
def sign(secret: str, ts: str, method: str, path: str) -> str:
    msg = f"{ts}:{method.upper()}:{path}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def verify(secret: str, ts: str, sig: str, method: str, path: str, now: float | None = None) -> bool:
    if not secret or not ts or not sig:
        return False
    try:
        skew = abs((now if now is not None else time.time()) - int(ts))
    except ValueError:
        return False
    if skew > MAX_SKEW_SECONDS:
        return False
    return hmac.compare_digest(sign(secret, ts, method, path), sig)


def signed_headers(secret: str, method: str, url: str) -> dict:
    ts = str(int(time.time()))
    return {"X-Bot-Link-Ts": ts, "X-Bot-Link-Sig": sign(secret, ts, method, urlparse(url).path or "/")}


# ───────────── وضعیت (حافظه + جدول settings) ─────────────
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_state() -> dict:
    try:
        db = dbm.SessionLocal()
        try:
            row = db.get(Setting, STATE_KEY)
            return dict((row.value or {}).get("v") or {}) if row else {}
        finally:
            db.close()
    except Exception:
        log.warning("bot-link state could not be read")
        return {}


def save_state(patch: dict) -> dict:
    with _lock:
        try:
            db = dbm.SessionLocal()
            try:
                row = db.get(Setting, STATE_KEY) or Setting(key=STATE_KEY, value={"v": {}})
                st = dict((row.value or {}).get("v") or {})
                st.update(patch)
                row.value = {"v": st}
                db.add(row)
                db.commit()
                return st
            finally:
                db.close()
        except Exception:
            log.warning("bot-link state could not be saved")
            return dict(patch)


def record_bot_seen(name: str = "", version: str = "") -> None:
    st = load_state()
    save_state({"bot_last_seen": _now(), "bot_name": (name or st.get("bot_name") or "")[:60],
                "bot_version": (version or st.get("bot_version") or "")[:30],
                "bot_seen_count": int(st.get("bot_seen_count") or 0) + 1})


# ───────────── درخواست‌های خروجی (سایت → ربات / خودش / Telegram) ─────────────
def _get(url: str, headers: dict | None = None, timeout: float = 60.0) -> httpx.Response:
    # تابع جداگانه تا در تست جایگزین شود. timeout بلند: بیدار شدن میزبان خوابیده ~۵۰ ثانیه طول می‌کشد.
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=20.0), follow_redirects=False) as c:
        return c.get(url, headers=headers or {})


def _try(fn, attempts: int, delay: float) -> dict:
    last = {"ok": False, "error": "not-run"}
    for i in range(max(1, attempts)):
        t0 = time.monotonic()
        try:
            r = fn()
            ms = int((time.monotonic() - t0) * 1000)
            last = {"ok": 200 <= r.status_code < 300, "status": r.status_code, "ms": ms}
            if last["ok"]:
                return last
        except Exception as exc:  # فقط نام خطا؛ متن آن ممکن است شامل URL/توکن باشد
            last = {"ok": False, "error": type(exc).__name__}
        if i < attempts - 1 and delay:
            time.sleep(delay * (i + 1))
    return last


def ping_bot(s, attempts=3, delay=8.0) -> dict:
    url = f"{s.bot_public_url}/ping"
    hdr = signed_headers(s.bot_link_secret, "GET", url) if s.bot_link_secret else {}
    return _try(lambda: _get(url, hdr), attempts, delay)


def ping_self(s, attempts=2, delay=5.0) -> dict:
    return _try(lambda: _get(f"{s.public_base_url}/health", timeout=40.0), attempts, delay)


def check_telegram(s, attempts=2, delay=3.0) -> dict:
    token = (s.telegram_bot_token or "").strip()
    base = (s.telegram_api_base_url or "https://api.telegram.org").rstrip("/")
    holder = {}

    def call():
        r = _get(f"{base}/bot{token}/getMe", timeout=20.0)
        try:
            holder["username"] = (r.json().get("result") or {}).get("username", "")
        except Exception:
            holder["username"] = ""
        return r

    out = _try(call, attempts, delay)
    if out.get("ok"):
        out["username"] = holder.get("username", "")
    return out


def run_cycle(attempts: int = 3, delay: float = 8.0) -> dict:
    """یک دور کامل بررسی/ping؛ نتیجه در وضعیت ذخیره می‌شود."""
    s = get_settings()
    res: dict = {}
    patch: dict = {"last_cycle": _now()}
    if s.bot_public_url:
        r = res["bot"] = ping_bot(s, attempts, delay)
        patch["site_to_bot"] = {**r, "at": _now()}
        if r["ok"]:
            patch["site_to_bot_ok_at"] = patch["site_to_bot"]["at"]
    if s.public_base_url:
        r = res["self"] = ping_self(s, max(1, attempts - 1), delay)
        patch["self_ping"] = {**r, "at": _now()}
    if (s.telegram_bot_token or "").strip():
        r = res["telegram"] = check_telegram(s, max(1, attempts - 1), delay)
        patch["telegram"] = {**r, "at": _now()}
    save_state(patch)
    return res


def start_background():
    """thread سبک داخل پردازش وب. اگر چیزی برای ping تنظیم نشده باشد شروع نمی‌شود."""
    s = get_settings()
    if not s.bot_link_enabled:
        return None
    if not (s.bot_public_url or s.public_base_url or (s.telegram_bot_token or "").strip()):
        return None
    stop = threading.Event()

    def loop():
        stop.wait(15)  # بگذار اپ کامل بالا بیاید
        while not stop.is_set():
            cfg = get_settings()
            try:
                run_cycle()
            except Exception:
                log.exception("bot-link cycle failed")
            stop.wait(cfg.bot_link_interval * random.uniform(0.9, 1.1))

    t = threading.Thread(target=loop, name="bot-link", daemon=True)
    t.start()
    log.info("bot-link loop started (interval=%ss)", s.bot_link_interval)
    return t, stop
