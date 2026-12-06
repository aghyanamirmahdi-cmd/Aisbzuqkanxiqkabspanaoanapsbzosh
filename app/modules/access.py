from fastapi import Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from app.core.db import get_db, utcnow
from app.core.deps import current_user
from app.users.models import OWNER, ROLE_RANK, User
from .models import Entitlement, Module


def check_access(db: Session, user: User, m: Module) -> tuple[bool, str]:
    """مرجع واحد برای مجوز ماژول؛ grantها از خرید/اشتراک مستقل‌اند."""
    from app.subscriptions.models import PlanModule, Subscription

    if not m.is_active:
        return False, "inactive"
    if user.role == OWNER:
        return True, "owner"
    if ROLE_RANK.get(user.role, -1) < ROLE_RANK.get(m.min_role, 0):
        return False, "role"

    now = utcnow()
    ent = db.scalar(select(Entitlement).where(
        Entitlement.user_id == user.id, Entitlement.module_id == m.id,
        or_(Entitlement.expires_at.is_(None), Entitlement.expires_at > now)
    ).order_by(Entitlement.id.desc()).limit(1))
    sub = db.scalar(select(Subscription.id).join(PlanModule, PlanModule.plan_id == Subscription.plan_id).where(
        Subscription.user_id == user.id, Subscription.status == "active",
        Subscription.expires_at > now, PlanModule.module_id == m.id).limit(1))

    # حساب‌های مدیریت‌شده فقط از grant، trial، purchase یا اشتراک معتبر اجازه می‌گیرند.
    if user.module_access_managed:
        if ent:
            ok, reason = True, ent.source
        elif sub:
            ok, reason = True, "subscription"
        else:
            return False, "entitlement_required"
    else:
        if ent:
            ok, reason = True, ent.source
        elif not m.is_paid:
            ok, reason = True, "free"
        elif sub:
            ok, reason = True, "subscription"
        else:
            return False, "payment_required"

    # Question Bank دارای نقش/قابلیت‌های داخلی مستقل است؛ داشتن ماژول به‌تنهایی کافی نیست.
    if m.key == "question_bank":
        from app.modules.impl.question_bank.models import QBUserAccess
        qb_access = db.scalar(select(QBUserAccess).where(
            QBUserAccess.user_id == user.id, QBUserAccess.enabled.is_(True)))
        if not qb_access:
            return False, "question_bank_access_required"
    return ok, reason


def require_module(key: str):
    def dep(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        m = db.scalar(select(Module).where(Module.key == key))
        if not m:
            raise HTTPException(404, "ماژول یافت نشد")
        ok, reason = check_access(db, user, m)
        if not ok:
            raise HTTPException(402 if reason == "payment_required" else 403, "دسترسی به این ماژول ندارید")
        return user
    return dep
