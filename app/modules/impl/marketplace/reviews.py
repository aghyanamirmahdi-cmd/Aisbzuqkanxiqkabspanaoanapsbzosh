"""نظرات و امتیاز محصولات.

قواعد:
- فقط خریدار واقعی (سفارش پرداخت‌شدهٔ همان محصول) می‌تواند نظر بدهد؛ کالای فیزیکی از زمان «ارسال‌شده» به بعد.
- هر کاربر برای هر محصول یک نظر دارد؛ ثبت دوباره، همان نظر را ویرایش می‌کند.
- امتیاز ۱ تا ۵؛ متن اختیاری (حداکثر ۲۰۰۰ نویسه). متن فقط به‌صورت متن ساده نمایش داده می‌شود.
- فروشندهٔ همان محصول می‌تواند پاسخ بدهد؛ مالک پلتفرم می‌تواند نظر را مخفی/منتشر کند.
- میانگین/تعداد امتیاز روی خود Product (rating_sum/rating_count) نگه‌داری و فقط از نظرات منتشرشده محاسبه می‌شود.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select, and_
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db, utcnow
from app.core.deps import current_user, require_owner
from app.core.security import rate_limit
from app.modules.access import require_module
from app.notifications.models import Notification
from app.users.models import User

from .models import OrderItem, Product, ProductReview, Store, VendorOrder
from .permissions import require_vendor
from .pricing import iso_utc, rating_fields

router = APIRouter(prefix="/api/m/marketplace", tags=["marketplace-reviews"])
mod = Depends(require_module("marketplace"))

# کالای دیجیتال/خدمت از لحظهٔ پرداخت؛ کالای فیزیکی از زمان ارسال به بعد
PAID_STATES = ("paid", "processing", "shipped", "delivered", "completed", "partially_refunded")
SHIPPED_STATES = ("shipped", "delivered", "completed", "partially_refunded")


class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    body: str = Field("", max_length=2000)

    @field_validator("body")
    @classmethod
    def clean_body(cls, v: str) -> str:
        return "\n".join(line.rstrip() for line in v.strip().splitlines())[:2000]


class ReplyIn(BaseModel):
    text: str = Field(min_length=2, max_length=1000)

    @field_validator("text")
    @classmethod
    def clean_text(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("متن پاسخ کوتاه است")
        return v


class ModerateIn(BaseModel):
    action: str = Field(pattern="^(hide|publish)$")
    reason: str = Field("", max_length=300)


# ───────────────────────── کمکی‌ها ─────────────────────────

def _notify(db: Session, uid: int, title: str, body: str) -> None:
    db.add(Notification(user_id=uid, title=title, body=body))


def _public_product_or_404(db: Session, product_id: int) -> tuple[Product, Store]:
    p = db.get(Product, product_id)
    s = db.get(Store, p.store_id) if p else None
    if not p or p.status != "published" or not s or s.status != "approved" or not s.is_public:
        raise HTTPException(404, "محصول یافت نشد")
    return p, s


def purchase_order_id(db: Session, user_id: int, product_id: int) -> int | None:
    """شناسهٔ سفارشی که به کاربر اجازهٔ نظر دادن می‌دهد (یا None)."""
    return db.scalar(
        select(VendorOrder.id).join(OrderItem, OrderItem.order_id == VendorOrder.id)
        .where(OrderItem.product_id == product_id, VendorOrder.customer_id == user_id,
               VendorOrder.payment_status == "paid",
               or_(and_(OrderItem.product_type != "physical", VendorOrder.status.in_(PAID_STATES)),
                   and_(OrderItem.product_type == "physical", VendorOrder.status.in_(SHIPPED_STATES))))
        .order_by(VendorOrder.id.desc()).limit(1))


def has_bought(db: Session, user_id: int, product_id: int) -> bool:
    """خرید پرداخت‌شده (حتی اگر هنوز ارسال نشده) — برای پیام راهنمای «پس از دریافت کالا می‌توانید نظر بدهید»."""
    return bool(db.scalar(
        select(VendorOrder.id).join(OrderItem, OrderItem.order_id == VendorOrder.id)
        .where(OrderItem.product_id == product_id, VendorOrder.customer_id == user_id,
               VendorOrder.payment_status == "paid", VendorOrder.status.in_(PAID_STATES)).limit(1)))


def recompute_rating(db: Session, product_id: int) -> None:
    cnt, total = db.execute(select(func.count(ProductReview.id), func.coalesce(func.sum(ProductReview.rating), 0))
                            .where(ProductReview.product_id == product_id, ProductReview.status == "published")).one()
    p = db.get(Product, product_id)
    if p:
        p.rating_count, p.rating_sum = int(cnt), int(total)


def _author(name: str) -> str:
    first = (name or "").strip().split(" ")[0][:20]
    return first + "…" if first else "کاربر"


def _review_dict(r: ProductReview, author: str, viewer_id: int | None) -> dict:
    return {"id": r.id, "rating": r.rating, "body": r.body, "author": _author(author), "verified": True,
            "created_at": iso_utc(r.created_at), "edited": bool(r.updated_at and r.created_at and (r.updated_at - r.created_at).total_seconds() > 60),
            "vendor_reply": r.vendor_reply or "", "vendor_replied_at": iso_utc(r.vendor_replied_at),
            "mine": viewer_id is not None and r.user_id == viewer_id,
            **({"status": r.status} if viewer_id is not None and r.user_id == viewer_id else {})}


def _summary(db: Session, product_id: int) -> dict:
    rows = dict(db.execute(select(ProductReview.rating, func.count(ProductReview.id))
                           .where(ProductReview.product_id == product_id, ProductReview.status == "published")
                           .group_by(ProductReview.rating)).all())
    cnt = sum(rows.values())
    total = sum(k * v for k, v in rows.items())
    return {"count": cnt, "avg": round(total / cnt, 1) if cnt else None,
            "distribution": {str(i): int(rows.get(i, 0)) for i in range(1, 6)}}


# ───────────────────────── خریداران ─────────────────────────

@router.get("/products/{product_id}/reviews")
def list_reviews(product_id: int, page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=30),
                 sort: str = Query("new", pattern="^(new|high|low)$"), user: User = Depends(current_user),
                 db: Session = Depends(get_db), _=mod):
    _public_product_or_404(db, product_id)
    stmt = (select(ProductReview, User.name).join(User, User.id == ProductReview.user_id)
            .where(ProductReview.product_id == product_id, ProductReview.status == "published"))
    order = {"new": (ProductReview.created_at.desc(), ProductReview.id.desc()),
             "high": (ProductReview.rating.desc(), ProductReview.id.desc()),
             "low": (ProductReview.rating.asc(), ProductReview.id.desc())}[sort]
    rows = db.execute(stmt.order_by(*order).offset((page - 1) * page_size).limit(page_size)).all()
    mine = db.scalar(select(ProductReview).where(ProductReview.product_id == product_id, ProductReview.user_id == user.id))
    can = purchase_order_id(db, user.id, product_id) is not None
    reason = ""
    if not can:
        reason = ("پس از ارسال کالا می‌توانید نظر بدهید" if has_bought(db, user.id, product_id)
                  else "فقط خریداران این محصول می‌توانند نظر ثبت کنند")
    return {"summary": _summary(db, product_id), "page": page,
            "items": [_review_dict(r, n, user.id) for r, n in rows],
            "can_review": can, "cannot_review_reason": reason,
            "my_review": _review_dict(mine, user.name, user.id) if mine else None}


@router.put("/products/{product_id}/reviews/mine")
def save_my_review(product_id: int, body: ReviewIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db), _=mod):
    rate_limit(f"marketplace:review:user:{user.id}", 20, 3600)
    p, s = _public_product_or_404(db, product_id)
    order_id = purchase_order_id(db, user.id, product_id)
    if order_id is None:
        raise HTTPException(403, "فقط خریداران این محصول (پس از پرداخت و ارسال) می‌توانند نظر ثبت کنند")
    r = db.scalar(select(ProductReview).where(ProductReview.product_id == product_id, ProductReview.user_id == user.id))
    created = r is None
    if created:
        r = ProductReview(product_id=product_id, user_id=user.id, order_id=order_id, rating=body.rating, body=body.body)
        db.add(r)
    else:
        r.rating, r.body = body.rating, body.body  # وضعیت (مثلاً مخفی‌شده توسط مدیر) با ویرایش عوض نمی‌شود
        r.updated_at = utcnow()
    db.flush()
    recompute_rating(db, product_id)
    if created:
        _notify(db, s.vendor_id, "نظر جدید برای محصول", f"«{p.name}» امتیاز {body.rating} از ۵ گرفت.")
    db.commit()
    db.refresh(p)
    return {"id": r.id, "status": r.status, "created": created, **rating_fields(p)}


@router.delete("/products/{product_id}/reviews/mine")
def delete_my_review(product_id: int, user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    r = db.scalar(select(ProductReview).where(ProductReview.product_id == product_id, ProductReview.user_id == user.id))
    if not r:
        raise HTTPException(404, "نظری ثبت نکرده‌اید")
    db.delete(r)
    db.flush()
    recompute_rating(db, product_id)
    db.commit()
    return {"deleted": True}


# ───────────────────────── فروشنده ─────────────────────────

def _vendor_review_or_404(db: Session, review_id: int, user: User) -> tuple[ProductReview, Product]:
    r = db.get(ProductReview, review_id)
    p = db.get(Product, r.product_id) if r else None
    s = db.get(Store, p.store_id) if p else None
    if not r or not s or s.vendor_id != user.id:
        raise HTTPException(404, "نظر یافت نشد")
    return r, p


@router.get("/vendor/reviews")
def vendor_reviews(unanswered: bool = False, page: int = Query(1, ge=1),
                   user: User = Depends(require_vendor("can_publish_products")),
                   db: Session = Depends(get_db), _=mod):
    stmt = (select(ProductReview, Product.name, User.name).join(Product, Product.id == ProductReview.product_id)
            .join(Store, Store.id == Product.store_id).join(User, User.id == ProductReview.user_id)
            .where(Store.vendor_id == user.id, ProductReview.status == "published"))
    if unanswered:
        stmt = stmt.where(ProductReview.vendor_reply == "")
    rows = db.execute(stmt.order_by(ProductReview.created_at.desc(), ProductReview.id.desc())
                      .offset((page - 1) * 30).limit(30)).all()
    return [{**_review_dict(r, un, None), "product_id": r.product_id, "product_name": pn} for r, pn, un in rows]


@router.post("/reviews/{review_id}/reply")
def reply_review(review_id: int, body: ReplyIn, user: User = Depends(require_vendor("can_publish_products")),
                 db: Session = Depends(get_db), _=mod):
    rate_limit(f"marketplace:review-reply:user:{user.id}", 60, 3600)
    r, p = _vendor_review_or_404(db, review_id, user)
    first = not r.vendor_reply
    r.vendor_reply, r.vendor_replied_at, r.vendor_replied_by = body.text, utcnow(), user.id
    if first:
        _notify(db, r.user_id, "پاسخ فروشنده به نظر شما", f"فروشنده به نظر شما دربارهٔ «{p.name}» پاسخ داد.")
    db.commit()
    return {"id": r.id, "vendor_reply": r.vendor_reply}


@router.delete("/reviews/{review_id}/reply")
def delete_reply(review_id: int, user: User = Depends(require_vendor("can_publish_products")),
                 db: Session = Depends(get_db), _=mod):
    r, _p = _vendor_review_or_404(db, review_id, user)
    r.vendor_reply, r.vendor_replied_at, r.vendor_replied_by = "", None, None
    db.commit()
    return {"deleted": True}


# ───────────────────────── مالک پلتفرم (مدیریت محتوا) ─────────────────────────

@router.get("/admin/reviews")
def admin_reviews(status: str = Query("published", pattern="^(published|hidden)$"), page: int = Query(1, ge=1),
                  owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    rows = db.execute(select(ProductReview, Product.name, User.name, User.id)
                      .join(Product, Product.id == ProductReview.product_id)
                      .join(User, User.id == ProductReview.user_id).where(ProductReview.status == status)
                      .order_by(ProductReview.created_at.desc(), ProductReview.id.desc())
                      .offset((page - 1) * 50).limit(50)).all()
    return [{**_review_dict(r, un, None), "product_id": r.product_id, "product_name": pn, "user_id": uid,
             "status": r.status, "moderation_reason": r.moderation_reason} for r, pn, un, uid in rows]


@router.post("/admin/reviews/{review_id}/moderate")
def moderate_review(review_id: int, body: ModerateIn, request: Request, owner: User = Depends(require_owner),
                    db: Session = Depends(get_db)):
    r = db.get(ProductReview, review_id)
    if not r:
        raise HTTPException(404, "نظر یافت نشد")
    r.status = "hidden" if body.action == "hide" else "published"
    r.moderation_reason = body.reason if body.action == "hide" else ""
    db.flush()
    recompute_rating(db, r.product_id)
    audit(db, owner, "marketplace.review." + body.action, str(r.id), {"product_id": r.product_id, "reason": body.reason}, request)
    db.commit()
    return {"id": r.id, "status": r.status}
