"""توکن دعوت: تصادفی و غیرقابل‌حدس؛ فقط هش در دیتابیس. توکن خام یک‌بار هنگام ساخت نمایش داده می‌شود."""
import hashlib
import hmac
import secrets
from datetime import datetime


def new_token() -> str:
    return secrets.token_urlsafe(24)  # ۱۹۲ بیت


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def invite_usable(inv, now: datetime) -> tuple[bool, str]:
    """inv: هر شیئی با revoked/expires_at/max_uses/uses. دلیل رد، یکسان و بدون افشا به کاربر برمی‌گردد."""
    if inv.revoked:
        return False, "revoked"
    if inv.expires_at is not None and inv.expires_at <= now:
        return False, "expired"
    if inv.max_uses is not None and inv.uses >= inv.max_uses:
        return False, "exhausted"
    return True, "ok"


def token_matches(raw: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(raw), stored_hash)
