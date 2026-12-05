from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.audit import activity
from app.core.config import get_settings
from app.core.db import get_db, utcnow
from app.core.deps import current_user
from app.modules.models import Module
from app.modules.registry import IMPLEMENTATIONS
from app.users.models import User
from . import service
from .gateway import GatewayNotConfigured, get_gateway
from .models import Payment, Plan, PlanModule, Subscription

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions"])


def plan_dict(db: Session, p: Plan):
    keys = db.scalars(select(Module.key).join(PlanModule, PlanModule.module_id == Module.id)
                      .where(PlanModule.plan_id == p.id)).all()
    return dict(id=p.id, key=p.key, name=p.name, interval=p.interval, price=p.price, currency=p.currency,
                is_active=p.is_active, modules=keys)


@router.get("/plans")
def plans(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [plan_dict(db, p) for p in db.scalars(select(Plan).where(Plan.is_active.is_(True)))]


@router.get("/me")
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    subs = db.execute(select(Subscription, Plan).join(Plan, Plan.id == Subscription.plan_id)
                      .where(Subscription.user_id == user.id).order_by(Subscription.id.desc())).all()
    pays = db.scalars(select(Payment).where(Payment.user_id == user.id).order_by(Payment.id.desc()).limit(50)).all()
    now = utcnow()
    return dict(
        subscriptions=[dict(plan=p.name, status=s.status, expires_at=s.expires_at.isoformat(),
                            active=s.status == "active" and s.expires_at > now) for s, p in subs],
        payments=[dict(id=x.id, kind=x.kind, amount=x.amount, discount=x.discount, currency=x.currency,
                       status=x.status, created_at=x.created_at.isoformat()) for x in pays])


class TrialIn(BaseModel):
    module_key: str


@router.post("/trial", status_code=201)
def trial(body: TrialIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m = db.scalar(select(Module).where(Module.key == body.module_key, Module.is_active.is_(True)))
    if not m or not m.is_paid:
        raise HTTPException(400, "ماژول پولی فعال با این شناسه وجود ندارد")
    e = service.grant_trial(db, user.id, m)
    activity(db, user, "trial.start", {"module": m.key})
    db.commit()
    return dict(expires_at=e.expires_at.isoformat())


class CheckoutIn(BaseModel):
    plan_key: str
    coupon: str | None = Field(None, max_length=40)


@router.post("/checkout")
def checkout(body: CheckoutIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    plan = db.scalar(select(Plan).where(Plan.key == body.plan_key, Plan.is_active.is_(True)))
    if not plan:
        raise HTTPException(404, "پلن یافت نشد")
    discount, coupon = service.apply_coupon(db, body.coupon, plan.price)
    gw = get_gateway(get_settings().payment_provider)
    pay = Payment(user_id=user.id, plan_id=plan.id, kind="subscription", amount=plan.price - discount,
                  discount=discount, currency=plan.currency, provider=gw.name)
    try:
        url = gw.create_payment(pay, str(request.base_url) + f"api/subscriptions/callback/{gw.name}")
    except GatewayNotConfigured:
        raise HTTPException(501, "درگاه پرداخت هنوز پیکربندی نشده است")
    if coupon:
        coupon.used += 1
    db.add(pay)
    db.commit()
    return dict(payment_id=pay.id, redirect_url=url)


@router.get("/callback/{provider}")
def callback(provider: str, request: Request, db: Session = Depends(get_db)):
    gw = get_gateway(provider)
    try:
        ref, paid = gw.verify(dict(request.query_params))
    except GatewayNotConfigured:
        raise HTTPException(501, "درگاه پرداخت پیکربندی نشده است")
    pay = db.scalar(select(Payment).where(Payment.provider == gw.name, Payment.provider_ref == ref))
    if not pay:
        raise HTTPException(404, "پرداخت یافت نشد")
    if paid:
        service.activate_payment(db, pay)
    else:
        pay.status = "failed"
    db.commit()
    return dict(status=pay.status)
