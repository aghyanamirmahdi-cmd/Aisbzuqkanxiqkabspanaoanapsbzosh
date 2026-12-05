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


def rate_limit(key: str, limit: int, window: int) -> None:
    """محدودساز ساده درون‌پردازشی (برای چند instance باید به Redis منتقل شود)."""
    now = time.monotonic()
    q = _hits[key]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "تعداد درخواست‌ها زیاد است؛ کمی بعد تلاش کنید")
    q.append(now)


def reset_rate_limits() -> None:
    _hits.clear()
