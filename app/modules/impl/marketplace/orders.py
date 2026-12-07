"""ثبت سفارش چندفروشنده‌ای، رزرو موجودی، نهایی‌سازی پرداخت و ثبت درآمد در دفترکل.

اصول:
- قیمت‌ها فقط از دیتابیس خوانده می‌شود و در OrderItem به‌صورت snapshot ثبت می‌شود.
- موجودی با UPDATE شرطی (stock_qty >= q) رزرو می‌شود؛ روی SQLite و PostgreSQL اتمیک است.
- رزرو فقط یک‌بار آزاد می‌شود (انتقال وضعیت pending_payment → expired/failed/cancelled).
- نهایی‌سازی پرداخت idempotent است؛ ledger reference یکتا از ثبت دوباره جلوگیری می‌کند.
"""
import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.notifications.models import Notification
from app.users.models import OWNER, User

from .models import (Cart, CartItem, Checkout, MarketplacePayment, OrderItem, PaymentEvent, Product, Store,
                     VendorOrder)
from .pricing import effective_discount
from .service import commission_for, ledger_post

CHECKOUT_TTL = timedelta(minutes=30)
SHIPPING_FIELDS = ("full_name", "phone", "province", "city", "address", "postal_code")


def _notify(db: Session, uid: int, title: str, body: str) -> None:
    db.add(Notification(user_id=uid, title=title, body=body))


def _notify_owner(db: Session, title: str, body: str) -> None:
    owner = db.scalar(select(User).where(User.role == OWNER).order_by(User.id).limit(1))
    if owner:
        _notify(db, owner.id, title, body)


def clean_shipping(raw: dict | None, needs_physical: bool) -> dict:
    raw = raw or {}
    out = {k: str(raw.get(k, "") or "").strip()[:300] for k in SHIPPING_FIELDS}
    if needs_physical:
        missing = [k for k in ("full_name", "phone", "city", "address") if not out[k]]
        if missing:
            raise HTTPException(422, "برای کالای فیزیکی نام گیرنده، شماره تماس، شهر و آدرس کامل لازم است")
    return out


def _reserve_stock(db: Session, product_id: int, qty: int) -> bool:
    res = db.execute(update(Product).where(Product.id == product_id, Product.stock_qty >= qty)
                     .values(stock_qty=Product.stock_qty - qty))
    return res.rowcount == 1


def _release_stock(db: Session, checkout_id: int) -> None:
    rows = db.execute(select(OrderItem.product_id, OrderItem.quantity, OrderItem.product_type)
                      .join(VendorOrder, VendorOrder.id == OrderItem.order_id)
                      .where(VendorOrder.checkout_id == checkout_id)).all()
    for pid, qty, ptype in rows:
        if ptype == "physical":
            db.execute(update(Product).where(Product.id == pid).values(stock_qty=Product.stock_qty + qty))


def _close_checkout(db: Session, checkout: Checkout, new_status: str) -> bool:
    """pending_payment → (expired|failed|cancelled)، رزرو را دقیقاً یک‌بار آزاد می‌کند."""
    res = db.execute(update(Checkout).where(Checkout.id == checkout.id, Checkout.status == "pending_payment")
                     .values(status=new_status))
    if res.rowcount != 1:
        db.refresh(checkout)
        return False
    _release_stock(db, checkout.id)
    for o in db.scalars(select(VendorOrder).where(VendorOrder.checkout_id == checkout.id)):
        o.status = "cancelled"
        o.payment_status = "failed" if new_status == "failed" else "cancelled"
    pay = db.scalar(select(MarketplacePayment).where(MarketplacePayment.checkout_id == checkout.id))
    if pay and pay.status == "pending":
        pay.status = "failed"
    db.refresh(checkout)
    return True


def expire_stale_checkouts(db: Session) -> int:
    """سفارش‌های پرداخت‌نشدهٔ منقضی را می‌بندد و موجودی رزروشده را آزاد می‌کند."""
    now = utcnow()
    rows = db.scalars(select(Checkout).where(Checkout.status == "pending_payment", Checkout.expires_at.is_not(None),
                                             Checkout.expires_at < now).limit(200)).all()
    n = 0
    for c in rows:
        if _close_checkout(db, c, "expired"):
            n += 1
    if n:
        db.commit()
    return n


def create_checkout(db: Session, user: User, shipping: dict | None, note: str, provider: str) -> Checkout:
    expire_stale_checkouts(db)
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    rows = db.execute(select(CartItem, Product, Store).join(Product, Product.id == CartItem.product_id)
                      .join(Store, Store.id == Product.store_id).where(CartItem.cart_id == (cart.id if cart else 0))
                      .order_by(CartItem.id)).all() if cart else []
    if not rows:
        raise HTTPException(422, "سبد خرید خالی است")
    currency = None
    for ci, p, st in rows:
        if p.status != "published" or st.status != "approved" or not st.is_public:
            raise HTTPException(409, f"محصول «{p.name}» دیگر در دسترس نیست؛ آن را از سبد حذف کنید")
        if st.vendor_id == user.id:
            raise HTTPException(409, "خرید از فروشگاه خودتان مجاز نیست")
        if currency and currency != p.currency:
            raise HTTPException(409, "خرید هم‌زمان چند ارز در یک پرداخت پشتیبانی نمی‌شود")
        currency = p.currency
        if p.product_type == "physical" and ci.quantity > p.stock_qty:
            raise HTTPException(409, f"موجودی «{p.name}» کافی نیست")
    ship = clean_shipping(shipping, any(p.product_type == "physical" for _, p, _ in rows))

    groups: dict[int, list] = {}
    for ci, p, st in rows:
        groups.setdefault(st.vendor_id, []).append((ci, p, st))
    now = utcnow()
    # تخفیف مؤثر (دائمی/زمان‌دار) فقط یک‌بار و با ساعت سرور محاسبه می‌شود تا مجموع، سفارش و snapshot هم‌خوان بمانند.
    disc = {p.id: effective_discount(p, now) for _, p, _ in rows}
    total = sum((p.price_minor - disc[p.id]) * ci.quantity for ci, p, _ in rows)
    if total <= 0:
        raise HTTPException(422, "مبلغ سفارش باید بیشتر از صفر باشد")

    checkout = Checkout(public_id="CK" + secrets.token_urlsafe(18), customer_id=user.id, amount_minor=total,
                        currency=currency or "IRR", status="pending_payment", payment_provider=provider,
                        expires_at=now + CHECKOUT_TTL)
    db.add(checkout)
    db.flush()
    reserved: list[tuple[int, int]] = []
    try:
        for vendor_id, items in groups.items():
            order_total = sum((p.price_minor - disc[p.id]) * ci.quantity for ci, p, _ in items)
            order = VendorOrder(order_number="MP-" + now.strftime("%y%m%d") + "-" + secrets.token_hex(3).upper(),
                                checkout_id=checkout.id, vendor_id=vendor_id, customer_id=user.id,
                                total_minor=order_total, currency=checkout.currency, payment_status="pending",
                                status="pending_payment", shipping_snapshot=ship, customer_note=(note or "")[:500])
            db.add(order)
            db.flush()
            for ci, p, st in items:
                unit_net = p.price_minor - disc[p.id]
                line = unit_net * ci.quantity
                bps, fixed = commission_for(db, st, p, now)
                commission = min(line, (line * bps) // 10000 + fixed)
                if p.product_type == "physical":
                    if not _reserve_stock(db, p.id, ci.quantity):
                        raise HTTPException(409, f"موجودی «{p.name}» کافی نیست")
                    reserved.append((p.id, ci.quantity))
                db.add(OrderItem(order_id=order.id, product_id=p.id, store_id=st.id, store_name=st.name,
                                 product_name=p.name, product_type=p.product_type, delivery_info=p.delivery_info or "",
                                 quantity=ci.quantity, unit_price_minor=p.price_minor, discount_minor=disc[p.id],
                                 commission_bps=bps, commission_minor=commission, line_total_minor=line,
                                 currency=p.currency))
        db.add(MarketplacePayment(checkout_id=checkout.id, provider=provider, amount_minor=total,
                                  currency=checkout.currency, status="pending"))
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    db.refresh(checkout)
    return checkout


def fail_checkout(db: Session, checkout: Checkout, status: str = "failed") -> None:
    _close_checkout(db, checkout, status)
    db.commit()


def finalize_paid(db: Session, checkout: Checkout, *, provider_ref: str, txn_ref: str) -> str:
    """بعد از تأیید معتبر درگاه صدا زده می‌شود. نتیجه: 'paid' | 'already_paid' | 'paid_unfulfillable'."""
    locked = db.scalar(select(Checkout).where(Checkout.id == checkout.id).with_for_update())
    checkout = locked or checkout
    if checkout.status == "paid":
        return "already_paid"
    orders = db.scalars(select(VendorOrder).where(VendorOrder.checkout_id == checkout.id)).all()
    pay = db.scalar(select(MarketplacePayment).where(MarketplacePayment.checkout_id == checkout.id))
    now = utcnow()
    outcome = "paid"
    if checkout.status in ("expired", "failed", "cancelled"):
        # مشتری پس از آزادسازی رزرو پرداخت کرده؛ تلاش می‌کنیم دوباره رزرو کنیم.
        items = db.execute(select(OrderItem, Product).join(Product, Product.id == OrderItem.product_id)
                           .join(VendorOrder, VendorOrder.id == OrderItem.order_id)
                           .where(VendorOrder.checkout_id == checkout.id)).all()
        done: list[tuple[int, int]] = []
        ok = True
        for it, p in items:
            if it.product_type != "physical":
                continue
            if _reserve_stock(db, p.id, it.quantity):
                done.append((p.id, it.quantity))
            else:
                ok = False
                break
        if not ok:
            for pid, qty in done:
                db.execute(update(Product).where(Product.id == pid).values(stock_qty=Product.stock_qty + qty))
            checkout.status = "paid_unfulfillable"
            for o in orders:
                o.status = "refund_required"
                o.payment_status = "paid"
                o.paid_at = now
            if pay:
                pay.status = "paid"
                pay.provider_txn_ref = txn_ref
                pay.verified_at = now
            _notify_owner(db, "پرداخت بدون موجودی", f"پرداخت سفارش {checkout.public_id} پس از انقضا انجام شد و موجودی کافی نیست؛ بازپرداخت دستی لازم است")
            db.commit()
            return "paid_unfulfillable"
    checkout.status = "paid"
    checkout.paid_at = now
    checkout.provider_ref = provider_ref
    if pay:
        pay.status = "paid"
        pay.provider_ref = provider_ref
        pay.provider_txn_ref = txn_ref
        pay.verified_at = now
    for o in orders:
        o.status = "paid"
        o.payment_status = "paid"
        o.paid_at = now
        items = db.scalars(select(OrderItem).where(OrderItem.order_id == o.id)).all()
        earning = sum(max(0, i.line_total_minor - i.commission_minor) for i in items)
        commission = sum(i.commission_minor for i in items)
        ledger_post(db, vendor_id=o.vendor_id, amount_minor=earning, currency=o.currency, entry_type="vendor_earning",
                    reference=f"order:{o.id}:earning", description=f"درآمد سفارش {o.order_number}",
                    checkout_id=checkout.id, order_id=o.id)
        if commission:
            ledger_post(db, vendor_id=None, amount_minor=commission, currency=o.currency,
                        entry_type="platform_commission", reference=f"order:{o.id}:commission",
                        description=f"کمیسیون سفارش {o.order_number}", checkout_id=checkout.id, order_id=o.id)
        _notify(db, o.vendor_id, "سفارش جدید پرداخت‌شده", f"سفارش {o.order_number} پرداخت شد")
        _notify(db, o.customer_id, "پرداخت موفق", f"سفارش {o.order_number} با موفقیت پرداخت شد")
    # فقط ردیف‌های همین سفارش از سبد حذف می‌شوند (محصول‌هایی که بعداً اضافه شده‌اند می‌مانند).
    paid_product_ids = [pid for (pid,) in db.execute(select(OrderItem.product_id).join(
        VendorOrder, VendorOrder.id == OrderItem.order_id).where(VendorOrder.checkout_id == checkout.id)).all()]
    cart = db.scalar(select(Cart).where(Cart.user_id == checkout.customer_id))
    if cart and paid_product_ids:
        for ci in db.scalars(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id.in_(paid_product_ids))):
            db.delete(ci)
    ev_key = f"paid:{provider_ref}"
    if not db.scalar(select(PaymentEvent.id).where(PaymentEvent.event_key == ev_key)) and pay:
        db.add(PaymentEvent(payment_id=pay.id, event_key=ev_key, event_type="verified_paid", payload_digest=txn_ref[:64]))
    db.commit()
    return outcome
