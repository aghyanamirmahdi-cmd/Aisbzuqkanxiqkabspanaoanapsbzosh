from datetime import timedelta
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.db import utcnow
from app.modules.models import Entitlement, Module
from .models import Coupon, Payment, Plan, Subscription

PERIOD = {"month": 30, "year": 365}


def apply_coupon(db: Session, code: str | None, amount: int) -> tuple[int, Coupon | None]:
    if not code:
        return 0, None
    c = db.scalar(select(Coupon).where(Coupon.code == code.strip().upper()))
    now = utcnow()
    if (not c or not c.is_active or (c.expires_at and c.expires_at < now)
            or (c.max_uses is not None and c.used >= c.max_uses)):
        raise HTTPException(400, "کد تخفیف نامعتبر است")
    return amount * c.percent // 100, c


def grant_subscription(db: Session, user_id: int, plan: Plan, days: int | None = None) -> Subscription:
    """ایجاد/تمدید اشتراک. اگر اشتراک فعال همان پلن باشد، از تاریخ انقضای فعلی تمدید می‌شود."""
    now = utcnow()
    days = days or PERIOD[plan.interval]
    sub = db.scalar(select(Subscription).where(Subscription.user_id == user_id, Subscription.plan_id == plan.id,
                                               Subscription.status == "active", Subscription.expires_at > now))
    if sub:
        sub.expires_at = sub.expires_at + timedelta(days=days)
    else:
        sub = Subscription(user_id=user_id, plan_id=plan.id, expires_at=now + timedelta(days=days))
        db.add(sub)
    return sub


def activate_payment(db: Session, payment: Payment) -> None:
    """پس از تأیید معتبر درگاه صدا زده می‌شود؛ idempotent."""
    if payment.status == "paid":
        return
    payment.status = "paid"
    if payment.kind == "subscription" and payment.plan_id:
        grant_subscription(db, payment.user_id, db.get(Plan, payment.plan_id))
    elif payment.kind == "module" and payment.module_id:
        db.add(Entitlement(user_id=payment.user_id, module_id=payment.module_id, source="purchase"))


def grant_trial(db: Session, user_id: int, module: Module, days: int = 7) -> Entitlement:
    if db.scalar(select(Entitlement.id).where(Entitlement.user_id == user_id, Entitlement.module_id == module.id,
                                              Entitlement.source == "trial")):
        raise HTTPException(409, "دوره آزمایشی قبلاً استفاده شده است")
    e = Entitlement(user_id=user_id, module_id=module.id, source="trial", expires_at=utcnow() + timedelta(days=days))
    db.add(e)
    return e
