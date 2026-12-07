"""کیف پول کاربر: شارژ کارت‌به‌کارت با تأیید دستی مدیر + پرداخت سفارش از موجودی کیف پول.

- شمارهٔ کارت مقصد فقط توسط مالک تنظیم می‌شود (Setting: mp_wallet_card).
- کاربر فقط مبلغ، شمارهٔ پیگیری و ۴ رقم آخر کارت خودش را ثبت می‌کند؛ شماره کامل کارت/CVV/رمز دریافت نمی‌شود.
- هیچ موجودی‌ای بدون تأیید مالک اضافه نمی‌شود. ثبت دفترکل با reference یکتا idempotent است.
"""
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db, utcnow
from app.core.deps import current_user, require_owner
from app.core.models import Setting
from app.core.security import rate_limit
from app.modules.access import require_module
from app.notifications.models import Notification
from app.users.models import User

from .models import WalletEntry, WalletTopup

router = APIRouter(prefix="/api/m/marketplace", tags=["marketplace-wallet"])
mod = Depends(require_module("marketplace"))
KEY = "mp_wallet_card"
DEFAULTS = {"enabled": False, "card_number": "", "holder": "", "bank": "", "note": "", "min_minor": 10000, "max_minor": 500_000_000}


def get_card(db: Session) -> dict:
    row = db.get(Setting, KEY)
    return {**DEFAULTS, **((row.value or {}).get("v") or {})} if row else dict(DEFAULTS)


def balance(db: Session, uid: int) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(WalletEntry.amount_minor), 0)).where(WalletEntry.user_id == uid)) or 0)


def wallet_post(db: Session, *, user_id, amount_minor, entry_type, reference, description="", created_by=None) -> bool:
    if db.scalar(select(WalletEntry.id).where(WalletEntry.reference == reference)):
        return False
    db.add(WalletEntry(user_id=user_id, amount_minor=amount_minor, entry_type=entry_type, reference=reference,
                       description=description[:300], created_by=created_by))
    return True


def wallet_debit(db: Session, user: User, amount_minor: int, reference: str, description: str) -> None:
    """کسر اتمیک (قفل ردیف کاربر روی PostgreSQL). commit نمی‌کند؛ فراخوان همراه سفارش commit می‌کند."""
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    if amount_minor <= 0 or balance(db, user.id) < amount_minor:
        raise HTTPException(409, "موجودی کیف پول کافی نیست")
    wallet_post(db, user_id=user.id, amount_minor=-amount_minor, entry_type="purchase", reference=reference, description=description)


def _notify(db, uid, title, body):
    db.add(Notification(user_id=uid, title=title, body=body))


def _fmt_card(n: str) -> str:
    return " ".join(n[i:i + 4] for i in range(0, len(n), 4))


class TopupIn(BaseModel):
    amount_minor: int = Field(gt=0, le=2_000_000_000)
    tracking_ref: str = Field(min_length=4, max_length=80)
    payer_last4: str = Field("", pattern=r"^(\d{4})?$")
    paid_at_text: str = Field("", max_length=80)
    note: str = Field("", max_length=500)


class CardSettingsIn(BaseModel):
    enabled: bool = False
    card_number: str = Field("", max_length=32)
    holder: str = Field("", max_length=120)
    bank: str = Field("", max_length=80)
    note: str = Field("", max_length=500)
    min_minor: int = Field(10000, ge=0, le=2_000_000_000)
    max_minor: int = Field(500_000_000, ge=1, le=2_000_000_000)


class DecisionIn(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    amount_minor: int | None = Field(default=None, gt=0, le=2_000_000_000)
    reason: str = Field("", max_length=500)


class AdjustIn(BaseModel):
    user_id: int = Field(gt=0)
    amount_minor: int = Field(ge=-2_000_000_000, le=2_000_000_000)
    reason: str = Field(min_length=3, max_length=300)


def _topup(t: WalletTopup) -> dict:
    return {"id": t.id, "amount_minor": t.amount_minor, "approved_amount_minor": t.approved_amount_minor, "tracking_ref": t.tracking_ref,
            "payer_last4": t.payer_last4, "paid_at_text": t.paid_at_text, "note": t.note, "status": t.status, "reason": t.reason,
            "created_at": t.created_at.isoformat(), "reviewed_at": t.reviewed_at.isoformat() if t.reviewed_at else None}


@router.get("/wallet")
def my_wallet(user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    card = get_card(db)
    entries = db.scalars(select(WalletEntry).where(WalletEntry.user_id == user.id).order_by(WalletEntry.id.desc()).limit(50)).all()
    topups = db.scalars(select(WalletTopup).where(WalletTopup.user_id == user.id).order_by(WalletTopup.id.desc()).limit(30)).all()
    public = None
    if card["enabled"] and card["card_number"]:
        public = {"card_number": card["card_number"], "card_number_formatted": _fmt_card(card["card_number"]), "holder": card["holder"],
                  "bank": card["bank"], "note": card["note"], "min_minor": card["min_minor"], "max_minor": card["max_minor"]}
    return {"balance_minor": balance(db, user.id), "currency": "IRR", "card": public,
            "entries": [{"type": e.entry_type, "amount_minor": e.amount_minor, "description": e.description, "created_at": e.created_at.isoformat()} for e in entries],
            "topups": [_topup(t) for t in topups]}


@router.post("/wallet/topups", status_code=201)
def create_topup(body: TopupIn, user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    rate_limit(f"marketplace:topup:user:{user.id}", 10, 86400)
    card = get_card(db)
    if not (card["enabled"] and card["card_number"]):
        raise HTTPException(409, "شارژ کیف پول فعلاً فعال نیست")
    if body.amount_minor < card["min_minor"] or body.amount_minor > card["max_minor"]:
        raise HTTPException(422, "مبلغ خارج از محدودهٔ مجاز شارژ است")
    ref = body.tracking_ref.strip()
    if db.scalar(select(WalletTopup.id).where(WalletTopup.tracking_ref == ref, WalletTopup.status.in_(("requested", "approved")))):
        raise HTTPException(409, "این شمارهٔ پیگیری قبلاً ثبت شده است")
    pending = db.scalar(select(func.count(WalletTopup.id)).where(WalletTopup.user_id == user.id, WalletTopup.status == "requested")) or 0
    if pending >= 5:
        raise HTTPException(409, "چند درخواست شارژ در انتظار بررسی دارید؛ تا تأیید آن‌ها صبر کنید")
    t = WalletTopup(user_id=user.id, amount_minor=body.amount_minor, tracking_ref=ref, payer_last4=body.payer_last4,
                    paid_at_text=body.paid_at_text.strip(), note=body.note.strip())
    db.add(t)
    owner = db.scalar(select(User).where(User.role == "owner").order_by(User.id).limit(1))
    if owner:
        _notify(db, owner.id, "درخواست شارژ کیف پول", f"کاربر {user.id} · {body.amount_minor} ریال · پیگیری {ref}")
    db.commit(); db.refresh(t)
    return _topup(t)


@router.post("/wallet/topups/{topup_id}/cancel")
def cancel_topup(topup_id: int, user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    t = db.scalar(select(WalletTopup).where(WalletTopup.id == topup_id, WalletTopup.user_id == user.id).with_for_update())
    if not t:
        raise HTTPException(404, "درخواست یافت نشد")
    if t.status != "requested":
        raise HTTPException(409, "این درخواست دیگر قابل لغو نیست")
    t.status = "cancelled"; db.commit()
    return {"status": t.status}


# ───────── مالک ─────────

@router.get("/admin/wallet/settings")
def get_settings_admin(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return get_card(db)


@router.put("/admin/wallet/settings")
def put_settings_admin(body: CardSettingsIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    num = re.sub(r"[\s\-]", "", body.card_number.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")))
    if num and not re.fullmatch(r"\d{16}", num):
        raise HTTPException(422, "شمارهٔ کارت باید ۱۶ رقم باشد")
    if body.enabled and not num:
        raise HTTPException(422, "برای فعال‌سازی، شمارهٔ کارت را وارد کنید")
    if body.min_minor > body.max_minor:
        raise HTTPException(422, "حداقل مبلغ از حداکثر بیشتر است")
    data = {**body.model_dump(), "card_number": num}
    row = db.get(Setting, KEY) or Setting(key=KEY)
    row.value = {"v": data}
    db.add(row)
    audit(db, owner, "marketplace.wallet.card_update", KEY, {"enabled": body.enabled, "last4": num[-4:]}, request)
    db.commit()
    return data


@router.get("/admin/wallet/topups")
def admin_topups(status: str | None = Query(None, pattern="^(requested|approved|rejected|cancelled)$"), page: int = Query(1, ge=1),
                 owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    stmt = select(WalletTopup, User).join(User, User.id == WalletTopup.user_id)
    if status:
        stmt = stmt.where(WalletTopup.status == status)
    rows = db.execute(stmt.order_by(WalletTopup.id.desc()).offset((page - 1) * 50).limit(50)).all()
    return [{**_topup(t), "user_id": u.id, "user_name": u.name, "user_email": u.email, "user_balance_minor": balance(db, u.id)} for t, u in rows]


@router.post("/admin/wallet/topups/{topup_id}/decision")
def topup_decision(topup_id: int, body: DecisionIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    t = db.scalar(select(WalletTopup).where(WalletTopup.id == topup_id).with_for_update())
    if not t:
        raise HTTPException(404, "درخواست یافت نشد")
    if t.status != "requested":
        raise HTTPException(409, "این درخواست قبلاً بررسی شده است")
    if body.action == "approve":
        amount = body.amount_minor or t.amount_minor
        wallet_post(db, user_id=t.user_id, amount_minor=amount, entry_type="topup", reference=f"topup:{t.id}",
                    description=f"شارژ کارت‌به‌کارت · پیگیری {t.tracking_ref}", created_by=owner.id)
        t.status = "approved"; t.approved_amount_minor = amount
        _notify(db, t.user_id, "کیف پول شارژ شد", f"{amount} ریال به کیف پول شما اضافه شد")
    else:
        t.status = "rejected"
        _notify(db, t.user_id, "درخواست شارژ رد شد", body.reason or "درخواست شارژ تأیید نشد")
    t.reason = body.reason; t.reviewed_by = owner.id; t.reviewed_at = utcnow()
    audit(db, owner, "marketplace.wallet.topup_decision", str(t.id), {"action": body.action, "amount_minor": t.approved_amount_minor}, request)
    db.commit()
    return {"status": t.status, "approved_amount_minor": t.approved_amount_minor}


@router.post("/admin/wallet/adjust")
def admin_adjust(body: AdjustIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    if body.amount_minor == 0:
        raise HTTPException(422, "مبلغ نمی‌تواند صفر باشد")
    if not db.get(User, body.user_id):
        raise HTTPException(404, "کاربر یافت نشد")
    db.scalar(select(User).where(User.id == body.user_id).with_for_update())
    if body.amount_minor < 0 and balance(db, body.user_id) + body.amount_minor < 0:
        raise HTTPException(409, "موجودی کاربر برای این کسر کافی نیست")
    wallet_post(db, user_id=body.user_id, amount_minor=body.amount_minor, entry_type="adjustment", reference="adj:" + secrets.token_urlsafe(12),
                description=body.reason, created_by=owner.id)
    _notify(db, body.user_id, "تغییر موجودی کیف پول", body.reason)
    audit(db, owner, "marketplace.wallet.adjust", str(body.user_id), {"amount_minor": body.amount_minor, "reason": body.reason}, request)
    db.commit()
    return {"balance_minor": balance(db, body.user_id)}
