import re, secrets
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.core.db import utcnow
from app.users.models import OWNER
from .models import (VendorProfile, Store, Product, Cart, CartItem, CommissionRule,
                     LedgerEntry, PayoutRequest)
from .pricing import effective_discount, price_fields, rating_fields


def slugify(value: str) -> str:
    s = re.sub(r"[^\w\u0600-\u06FF-]+", "-", value.strip().lower()).strip("-")
    return (s[:170] or secrets.token_hex(5))


def vendor_profile(db: Session, uid: int):
    return db.scalar(select(VendorProfile).where(VendorProfile.user_id == uid))


def public_store(store: Store):
    return {"id": store.id, "name": store.name, "slug": store.slug, "logo": store.logo_key,
            "cover": store.cover_key, "short_description": store.short_description,
            "description": store.description, "category_id": store.category_id,
            "contact_email": store.contact_email, "contact_phone": store.contact_phone, "address": store.address,
            "country": store.country, "city": store.city, "verification_status": store.verification_status,
            "policies": store.policies or {}, "created_at": store.created_at.isoformat()}


def public_product(p: Product, store: Store, now=None):
    now = now or utcnow()
    return {"id": p.id, "store_id": store.id, "store_name": store.name, "store_slug": store.slug,
            "name": p.name, "slug": p.slug, "short_description": p.short_description,
            "description": p.description, "image": p.main_image_key,
            **price_fields(p, now), **rating_fields(p),
            "currency": p.currency, "available": p.product_type != "physical" or p.stock_qty > 0,
            "product_type": p.product_type, "category_id": p.category_id, "is_featured": p.is_featured}


def get_cart(db: Session, uid: int):
    cart = db.scalar(select(Cart).where(Cart.user_id == uid))
    if not cart:
        cart = Cart(user_id=uid); db.add(cart); db.flush()
    return cart


def cart_view(db: Session, uid: int):
    cart = get_cart(db, uid); rows = db.execute(select(CartItem, Product, Store).join(Product, Product.id==CartItem.product_id).join(Store, Store.id==Product.store_id).where(CartItem.cart_id==cart.id)).all()
    items=[]; total=0; now=utcnow()
    for ci,p,s in rows:
        if p.status != "published" or s.status != "approved" or not s.is_public: continue
        unit=p.price_minor-effective_discount(p,now); line=unit*ci.quantity; total+=line
        items.append({"id":ci.id,"product_id":p.id,"quantity":ci.quantity,"product":public_product(p,s,now),"line_total_minor":line})
    return {"items":items,"subtotal_minor":total,"currency":items[0]["product"]["currency"] if items else "IRR"}


def commission_for(db: Session, store: Store, product: Product, at=None):
    at=at or utcnow()
    rules=list(db.scalars(select(CommissionRule).where(CommissionRule.is_active.is_(True), CommissionRule.effective_at<=at).order_by(CommissionRule.effective_at.desc())))
    for scope, sid in (("store",store.id),("category",product.category_id),("global",None)):
        for r in rules:
            if r.scope==scope and r.scope_id==sid:
                return r.rate_bps, r.fixed_fee_minor
    return 0, 0


def vendor_balance(db: Session, vendor_id: int, currency: str):
    return int(db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_minor),0)).where(
        LedgerEntry.vendor_id==vendor_id, LedgerEntry.currency==currency)) or 0)


def ledger_post(db: Session, *, vendor_id, amount_minor, currency, entry_type, reference, description="", checkout_id=None, order_id=None):
    existing=db.scalar(select(LedgerEntry.id).where(LedgerEntry.reference==reference))
    if existing: return False
    db.add(LedgerEntry(vendor_id=vendor_id, amount_minor=amount_minor, currency=currency,
                       entry_type=entry_type, reference=reference, description=description,
                       checkout_id=checkout_id, order_id=order_id))
    return True


def request_payout(db: Session, user_id: int, amount: int, currency: str):
    if amount <= 0: raise HTTPException(422,"مبلغ باید مثبت باشد")
    # SQLite/PostgreSQL write transaction serializes this reservation; unique ref makes retries idempotent.
    # Lock the vendor permission row to serialize concurrent reservations on PostgreSQL.
    from sqlalchemy import select
    from .models import VendorProfile
    db.scalar(select(VendorProfile).where(VendorProfile.user_id==user_id).with_for_update())
    bal=vendor_balance(db,user_id,currency)
    if amount > bal: raise HTTPException(409,"موجودی قابل تسویه کافی نیست")
    ref="payout:"+secrets.token_urlsafe(18)
    row=PayoutRequest(vendor_id=user_id,amount_minor=amount,currency=currency,reference=ref,status="pending_review")
    db.add(row); db.flush()
    ledger_post(db,vendor_id=user_id,amount_minor=-amount,currency=currency,entry_type="payout_reserved",reference=ref+":reserve",description="رزرو درخواست تسویه")
    return row
