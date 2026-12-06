"""اتصال دوطرفهٔ سایت ↔ ربات.

* ربات هر چند دقیقه به سایت درخواست می‌زند (/health + /api/bot-link/heartbeat) تا سرویس رایگان نخوابد.
* سایت هم هر چند دقیقه به ربات درخواست می‌زند (BOT_PUBLIC_URL/ping) تا میزبان ربات نخوابد،
  اتصال به Telegram Bot API را با getMe می‌سنجد و (اختیاری) آدرس عمومی خودش را هم صدا می‌زند.
* درخواست‌ها با امضای HMAC-SHA256 و زمان (ضد Replay) احراز هویت می‌شوند؛ هیچ توکنی لاگ نمی‌شود.
* هر شکست با «کد دلیل» (dns/timeout/ssl/refused/http_NNN/bad_signature/clock_skew/…) ذخیره می‌شود و پنل مالک
  «چرا وصل نیست» را نشان می‌دهد؛ redirect با حفظ متد و امضای تازه دنبال می‌شود.
"""
from __future__ import annotations

import json
import logging
import random
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urljoin

from app.botlink import protocol
from app.botlink.protocol import (HDR_CODE, HDR_TIME, HDR_SIG, HDR_TS, MAX_SKEW_SECONDS, classify, fingerprint,  # noqa: F401
                                  sign, signed_headers, verify, verify_detail)
from app.core import db as dbm
from app.core.config import get_settings
from app.core.models import Setting

log = logging.getLogger("botlink")

STATE_KEY = "bot_link_state"
USER_AGENT = "platform-bot-link/2.0"  # UA پیش‌فرض کتابخانه‌ها توسط بعضی WAFها (Cloudflare/ModSecurity) رد می‌شود
AUTH_FAIL_MIN_GAP = 30  # ثانیه؛ مهاجم با درخواست بی‌امضا نمی‌تواند دیتابیس را پر از نوشتن کند

_lock = threading.Lock()
_last_auth_fail_write = 0.0


# ───────────── وضعیت (جدول settings) ─────────────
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
    except Exception as exc:  # noqa: BLE001
        log.warning("bot-link state could not be read (%s)", type(exc).__name__)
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
        except Exception as exc:  # noqa: BLE001
            log.warning("bot-link state could not be saved (%s)", type(exc).__name__)
            return dict(patch)


def record_bot_seen(name: str = "", version: str = "") -> None:
    st = load_state()
    save_state({"bot_last_seen": _now(), "bot_name": (name or st.get("bot_name") or "")[:60],
                "bot_version": (version or st.get("bot_version") or "")[:30],
                "bot_seen_count": int(st.get("bot_seen_count") or 0) + 1})


def record_auth_failure(code: str) -> None:
    """تماس ردشده (امضا/ساعت/کلید) را ثبت می‌کند تا پنل بتواند «ربات می‌رسد ولی رد می‌شود» را نشان بدهد."""
    global _last_auth_fail_write
    now = time.time()
    if now - _last_auth_fail_write < AUTH_FAIL_MIN_GAP:
        return
    _last_auth_fail_write = now
    save_state({"last_auth_failure": {"code": code}, "last_auth_failure_at": _now()})


# ───────────── درخواست‌های خروجی (سایت → ربات / خودش / Telegram) ─────────────
class _Resp:
    def __init__(self, status_code: int, headers: dict, body: bytes):
        self.status_code, self.headers, self._body = status_code, headers, body

    def json(self):
        try:
            return json.loads(self._body.decode() or "{}")
        except Exception:  # noqa: BLE001
            return {}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # redirect را خودمان دنبال می‌کنیم تا امضا برای مسیر جدید دوباره ساخته شود
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _get(url: str, headers: dict | None = None, timeout: float = 60.0) -> _Resp:
    # تابع جداگانه تا در تست جایگزین شود. timeout بلند: بیدار شدن میزبان خوابیده ~۵۰ ثانیه طول می‌کشد.
    hdr = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*", **(headers or {})}
    req = urllib.request.Request(url, headers=hdr, method="GET")
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return _Resp(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(65536))
    except urllib.error.HTTPError as e:  # ۳xx/۴xx/۵xx پاسخ معتبرند، استثنا نیستند
        try:
            body = e.read(65536)
        except Exception:  # noqa: BLE001
            body = b""
        return _Resp(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, body)


def _follow(url: str, secret: str = "", timeout: float = 60.0, hops: int = 3) -> tuple[_Resp, str]:
    """GET با دنبال‌کردن redirect به همان سایت (مثل http→https یا www)؛ امضا برای هر مسیر تازه ساخته می‌شود."""
    cur = url
    for _ in range(hops + 1):
        r = _get(cur, signed_headers(secret, "GET", cur) if secret else {}, timeout)
        loc = (getattr(r, "headers", None) or {}).get("location")
        if r.status_code in (301, 302, 303, 307, 308) and loc:
            nxt = urljoin(cur, loc)
            if not protocol.same_site(cur, nxt) or (cur.startswith("https://") and nxt.startswith("http://")):
                raise _Redirect("redirect_offsite")
            cur = nxt
            continue
        return r, cur
    raise _Redirect("redirect_loop")


class _Redirect(Exception):
    pass


def _try(fn, attempts: int, delay: float) -> dict:
    last = {"ok": False, "error": "not-run"}
    for i in range(max(1, attempts)):
        t0 = time.monotonic()
        try:
            r = fn()
            ms = int((time.monotonic() - t0) * 1000)
            ok = 200 <= r.status_code < 300
            last = {"ok": ok, "status": r.status_code, "ms": ms}
            if not ok:
                hdrs = getattr(r, "headers", None) or {}
                last["error"] = hdrs.get(HDR_CODE.lower()) or f"http_{r.status_code}"
            if ok:
                return last
        except _Redirect as exc:
            last = {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001  فقط کد دلیل؛ متن آن ممکن است شامل URL/توکن باشد
            last = {"ok": False, "error": classify(exc)}
        if i < attempts - 1 and delay:
            time.sleep(delay * (i + 1))
    return last


def ping_bot(s, attempts=3, delay=8.0) -> dict:
    url = f"{s.bot_public_url}/ping"
    return _try(lambda: _follow(url, s.bot_link_secret, 60.0)[0], attempts, delay)


def ping_self(s, attempts=2, delay=5.0) -> dict:
    return _try(lambda: _follow(f"{s.public_base_url}/health", "", 40.0)[0], attempts, delay)


def check_telegram(s, attempts=2, delay=3.0) -> dict:
    token = (s.telegram_bot_token or "").strip()
    base = (s.telegram_api_base_url or "https://api.telegram.org").rstrip("/")
    holder: dict = {}

    def call():
        r = _get(f"{base}/bot{token}/getMe", None, 20.0)
        try:
            holder["username"] = (r.json().get("result") or {}).get("username", "")
        except Exception:  # noqa: BLE001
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


def describe_config(s) -> dict:
    """خلاصهٔ بدون رمز تنظیمات (برای لاگ شروع و پنل مالک)."""
    return {"enabled": s.bot_link_enabled, "secret_ok": len(s.bot_link_secret) >= 24,
            "fingerprint": fingerprint(s.bot_link_secret) if s.bot_link_secret else "",
            "bot_url": s.bot_public_url, "self_url": s.public_base_url,
            "token": bool((s.telegram_bot_token or "").strip()), "interval": s.bot_link_interval,
            "config_errors": list(getattr(s, "config_errors", []))}


def start_background():
    """thread سبک داخل پردازش وب. اگر چیزی برای ping تنظیم نشده باشد شروع نمی‌شود."""
    s = get_settings()
    c = describe_config(s)
    log.info("bot-link config: enabled=%s secret=%s%s bot_url=%s self_url=%s telegram_token=%s interval=%ss",
             c["enabled"], "ok" if c["secret_ok"] else "MISSING/short",
             f" (fingerprint {c['fingerprint']})" if c["fingerprint"] else "",
             "set" if c["bot_url"] else "-", "set" if c["self_url"] else "-", "set" if c["token"] else "-", c["interval"])
    for msg in c["config_errors"]:
        log.error("bot-link: %s", msg)
    if not c["secret_ok"]:
        log.error("bot-link: BOT_LINK_SECRET تنظیم نشده/کوتاه است؛ heartbeat ربات با ۵۰۳ رد می‌شود. بعد از تنظیم، سرویس را Restart کنید.")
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
