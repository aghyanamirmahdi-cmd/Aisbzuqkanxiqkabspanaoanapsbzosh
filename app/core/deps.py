import hmac
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session
from .db import get_db
from app.users.models import ADMIN, OWNER, ROLE_RANK, User


# مسیرهای ربات با نشست/کوکی کار نمی‌کنند و خودشان امضای HMAC را بررسی می‌کنند؛ CSRF برایشان بی‌معنی است.
CSRF_EXEMPT_PATHS = frozenset({"/api/bot-link/heartbeat", "/api/bot-link/link", "/api/bot-link/ingest",
                               "/api/bot-link/files", "/api/bot-link/file-ref"})


async def csrf_protect(request: Request):
    if request.url.path in CSRF_EXEMPT_PATHS:
        return
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        tok = request.session.get("csrf")
        hdr = request.headers.get("x-csrf-token", "")
        if not tok or not hmac.compare_digest(tok, hdr):
            raise HTTPException(403, "CSRF token نامعتبر است")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    uid = request.session.get("uid")
    if not uid:
        raise HTTPException(401, "ورود لازم است")
    u = db.get(User, uid)
    if not u or not u.is_active or u.session_version != request.session.get("sv"):
        request.session.pop("uid", None)
        raise HTTPException(401, "نشست نامعتبر است")
    # حساب‌های ساخته‌شده/بازنشانی‌شده با رمز موقت تا تغییر رمز فقط به مسیرهای احراز هویت دسترسی دارند.
    if u.must_change_password and not request.url.path.startswith("/api/auth/"):
        raise HTTPException(403, "برای ادامه ابتدا رمز عبور خود را تغییر دهید")
    return u


def require_staff(u: User = Depends(current_user)) -> User:
    if ROLE_RANK[u.role] < ROLE_RANK[ADMIN]:
        raise HTTPException(403, "دسترسی غیرمجاز")
    return u


def require_owner(u: User = Depends(current_user)) -> User:
    if u.role != OWNER:
        raise HTTPException(403, "فقط مالک پلتفرم")
    return u
