import hashlib
import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import HTTPException

_N, _R, _P = 2 ** 14, 8, 1


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=_N, r=_R, p=_P, dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


def check_password_policy(pw: str) -> None:
    if len(pw) < 10:
        raise HTTPException(422, "رمز عبور باید حداقل ۱۰ کاراکتر باشد")
    if pw.lower() == pw or pw.upper() == pw or not any(c.isdigit() for c in pw):
        raise HTTPException(422, "رمز عبور باید شامل حروف بزرگ و کوچک و عدد باشد")


_hits: dict[str, deque] = defaultdict(deque)


_redis = None
_redis_checked = False


def _get_redis():
    """اتصال اختیاری Redis: فقط با REDIS_URL و نصب بستهٔ redis فعال می‌شود؛ وگرنه None (حالت درون‌پردازشی)."""
    global _redis, _redis_checked
    if not _redis_checked:
        _redis_checked = True
        url = os.environ.get("REDIS_URL", "").strip()
        if url:
            try:
                import redis  # type: ignore
                _redis = redis.Redis.from_url(url, socket_timeout=0.3, socket_connect_timeout=0.3)
            except Exception:  # noqa: BLE001
                _redis = None
    return _redis


def _rate_limit_redis(client, key: str, limit: int, window: int) -> bool:
    """شمارندهٔ پنجرهٔ ثابت مشترک بین instanceها. True = مجاز."""
    rkey = "rl:" + key
    count = client.incr(rkey)
    if count == 1:
        client.expire(rkey, max(1, int(window)))
    return count <= limit


def rate_limit(key: str, limit: int, window: int) -> None:
    """محدودساز: با REDIS_URL مشترک بین instanceها؛ در غیر این صورت (یا خطای Redis) درون‌پردازشی."""
    client = _get_redis()
    if client is not None:
        try:
            if not _rate_limit_redis(client, key, limit, window):
                raise HTTPException(429, "تعداد درخواست‌ها زیاد است؛ کمی بعد تلاش کنید")
            return
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001  (Redis در دسترس نیست → fallback به حافظه)
            pass
    now = time.monotonic()
    q = _hits[key]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "تعداد درخواست‌ها زیاد است؛ کمی بعد تلاش کنید")
    q.append(now)


def reset_rate_limits() -> None:
    _hits.clear()
