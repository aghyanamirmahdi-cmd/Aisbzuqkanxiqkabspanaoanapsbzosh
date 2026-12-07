"""مسیرهای تجاری فروشگاه: checkout واقعی، بازگشت از درگاه، سفارش‌ها و آمار فروش.
در router.py با router.include_router(...) به همان prefix اضافه می‌شود."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import current_user, require_owner
from app.core.security import rate_limit
from app.modules.access import require_module
from app.users.models import OWNER, User

from . import orders as order_svc
from . import stats as stats_svc
from .models import Checkout, MarketplacePayment, OrderItem, Product, ShippingRecord, VendorOrder
from .payments import GatewayRejected, GatewayUnavailable, get_gateway, payment_status
from .permissions import require_vendor, store_for_vendor
from .service import vendor_profile

router = APIRouter(prefix="/api/m/marketplace", tags=["marketplace-commerce"])
mod = Depends(require_module("marketplace"))

STATUS_LABELS = {"pending_payment": "در انتظار پرداخت", "paid": "پرداخت‌شده", "processing": "در حال آماده‌سازی",
                 "shipped": "ارسال‌شده", "delivered": "تحویل‌شده", "completed": "تکمیل‌شده", "cancelled": "لغوشده",
                 "refunded": "بازپرداخت‌شده", "partially_refunded": "بازپرداخت جزئی", "refund_required": "نیازمند بازپرداخت"}


class Address(BaseModel):
    full_name: str = Field("", max_length=120)
    phone: str = Field("", max_length=40)
    province: str = Field("", max_length=100)
    city: str = Field("", max_length=100)
    address: str = Field("", max_length=300)
    postal_code: str = Field("", max_length=20)


class CheckoutIn(BaseModel):
    shipping: Address | None = None
    note: str = Field("", max_length=500)
    method: str = Field("gateway", pattern="^(gateway|wallet)$")


def _items_of(db: Session, order_ids: list[int]) -> dict[int, list[OrderItem]]:
    out: dict[int, list[OrderItem]] = {}
    if not order_ids:
        return out
    for it in db.scalars(select(OrderItem).where(OrderItem.order_id.in_(order_ids)).order_by(OrderItem.id)):
        out.setdefault(it.order_id, []).append(it)
    return out


def _item_dict(i: OrderItem, reveal_delivery: bool = False) -> dict:
    d = {"product_id": i.product_id, "name": i.product_name, "store_name": i.store_name, "quantity": i.quantity,
         "unit_price_minor": i.unit_price_minor, "discount_minor": i.discount_minor,
         "final_unit_price_minor": i.unit_price_minor - i.discount_minor, "line_total_minor": i.line_total_minor,
         "product_type": i.product_type}
    if reveal_delivery:
        d["delivery_info"] = i.delivery_info or ""
    return d


def _order_summary(o: VendorOrder, items: list[OrderItem]) -> dict:
    return {"id": o.id, "order_number": o.order_number, "total_minor": o.total_minor, "currency": o.currency,
            "status": o.status, "status_label": STATUS_LABELS.get(o.status, o.status), "payment_status": o.payment_status,
            "created_at": o.created_at.isoformat(), "paid_at": o.paid_at.isoformat() if o.paid_at else None,
            "items_count": sum(i.quantity for i in items), "items_preview": [i.product_name for i in items[:3]]}


def _callback_url(request: Request) -> str:
    base = get_settings().public_base_url or str(request.base_url).rstrip("/")
    return base + "/api/m/marketplace/payment/callback"


# ───────────────────────── وضعیت و checkout ─────────────────────────

@router.get("/status")
def status(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from app.modules.access import check_access
    from app.modules.models import Module
    m = db.scalar(select(Module).where(Module.key == "marketplace"))
    ok, reason = check_access(db, user, m) if m else (False, "missing")
    p = vendor_profile(db, user.id)
    pay = payment_status()
    flash = request.session.pop("mp_flash", None)
    from .wallet import balance as wallet_balance, get_card
    card = get_card(db)
    return {"wallet_balance_minor": wallet_balance(db, user.id), "wallet_topup_enabled": bool(card["enabled"] and card["card_number"]), "module_access": ok, "reason": reason, "vendor_status": p.status if p else None,
            "checkout_enabled": pay["enabled"], "checkout_reason": pay["reason"], "payment_provider": pay["provider"],
            "payment_label": pay["label"], "flash": flash}


@router.post("/checkout")
def checkout(body: CheckoutIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    rate_limit(f"marketplace:checkout:user:{user.id}", 12, 600)
    if body.method == "wallet":
        return _pay_with_wallet(body, request, user, db)
    try:
        gateway = get_gateway()
    except GatewayUnavailable:
        # Fail closed: بدون درگاه واقعی هیچ سفارش/رزروی ساخته نمی‌شود.
        raise HTTPException(503, "پرداخت فروشگاه فعلاً غیرفعال است؛ درگاه پرداخت پیکربندی نشده است")
    ck = order_svc.create_checkout(db, user, body.shipping.model_dump() if body.shipping else None, body.note, gateway.name)
    mobile = (body.shipping.phone if body.shipping else "") or ""
    try:
        start = gateway.start(amount_minor=ck.amount_minor, currency=ck.currency, callback_url=_callback_url(request),
                              description=f"سفارش {ck.public_id}", mobile=mobile)
    except GatewayRejected as exc:
        order_svc.fail_checkout(db, ck, "failed")
        raise HTTPException(502, str(exc) or "درگاه پرداخت درخواست را نپذیرفت")
    except GatewayUnavailable:
        order_svc.fail_checkout(db, ck, "failed")
        raise HTTPException(503, "ارتباط با درگاه پرداخت برقرار نشد؛ دوباره تلاش کنید")
    pay = db.scalar(select(MarketplacePayment).where(MarketplacePayment.checkout_id == ck.id))
    ck.provider_ref = start.provider_ref
    if pay:
        pay.provider_ref = start.provider_ref
    audit(db, user, "marketplace.checkout.create", ck.public_id, {"amount_minor": ck.amount_minor}, request)
    db.commit()
    return {"checkout_id": ck.public_id, "redirect_url": start.redirect_url, "amount_minor": ck.amount_minor,
            "currency": ck.currency, "provider": gateway.name, "expires_at": ck.expires_at.isoformat() if ck.expires_at else None}


def _pay_with_wallet(body: CheckoutIn, request: Request, user: User, db: Session):
    from .wallet import wallet_debit
    ck = order_svc.create_checkout(db, user, body.shipping.model_dump() if body.shipping else None, body.note, "wallet")
    try:
        if ck.currency != "IRR":
            raise HTTPException(409, "کیف پول فقط برای سفارش‌های ریالی قابل استفاده است")
        wallet_debit(db, user, ck.amount_minor, f"checkout:{ck.public_id}:wallet", f"پرداخت سفارش {ck.public_id}")
    except HTTPException:
        db.rollback()
        order_svc.fail_checkout(db, ck, "failed")
        raise
    order_svc.finalize_paid(db, ck, provider_ref="wallet:" + ck.public_id, txn_ref="wallet")
    audit(db, user, "marketplace.checkout.wallet_paid", ck.public_id, {"amount_minor": ck.amount_minor}, request)
    db.commit()
    return {"checkout_id": ck.public_id, "redirect_url": None, "paid": True, "amount_minor": ck.amount_minor,
            "currency": ck.currency, "provider": "wallet", "expires_at": None}


def _own_checkout(db: Session, public_id: str, user: User) -> Checkout:
    ck = db.scalar(select(Checkout).where(Checkout.public_id == public_id))
    if not ck or ck.customer_id != user.id:
        raise HTTPException(404, "پرداخت یافت نشد")
    return ck


@router.get("/checkout/{public_id}")
def checkout_state(public_id: str, user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    ck = _own_checkout(db, public_id, user)
    return {"checkout_id": ck.public_id, "status": ck.status, "amount_minor": ck.amount_minor, "currency": ck.currency,
            "paid_at": ck.paid_at.isoformat() if ck.paid_at else None}


@router.post("/checkout/{public_id}/cancel")
def checkout_cancel(public_id: str, user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    ck = _own_checkout(db, public_id, user)
    if ck.status != "pending_payment":
        raise HTTPException(409, "این پرداخت دیگر قابل لغو نیست")
    order_svc.fail_checkout(db, ck, "cancelled")
    return {"status": ck.status}


@router.post("/checkout/{public_id}/verify")
def checkout_reverify(public_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    """اگر کاربر پرداخت کرده ولی بازگشت از درگاه ناقص مانده، تأیید دوباره از سرور درگاه انجام می‌شود."""
    rate_limit(f"marketplace:reverify:user:{user.id}", 10, 600)
    ck = _own_checkout(db, public_id, user)
    if ck.status == "paid":
        return {"status": "paid"}
    pay = db.scalar(select(MarketplacePayment).where(MarketplacePayment.checkout_id == ck.id))
    if not pay or not pay.provider_ref:
        raise HTTPException(409, "این پرداخت به درگاه ارسال نشده است")
    try:
        gw = get_gateway()
        if gw.name != pay.provider:
            raise GatewayUnavailable()
        res = gw.verify(provider_ref=pay.provider_ref, amount_minor=pay.amount_minor, params={"Status": "OK"})
    except GatewayUnavailable:
        raise HTTPException(503, "تأیید پرداخت اکنون ممکن نیست؛ کمی بعد دوباره تلاش کنید")
    if not res.paid:
        raise HTTPException(409, "پرداخت موفق در درگاه پیدا نشد")
    outcome = order_svc.finalize_paid(db, ck, provider_ref=pay.provider_ref, txn_ref=res.txn_ref)
    return {"status": "paid" if outcome != "paid_unfulfillable" else "paid_unfulfillable"}


@router.get("/payment/callback", include_in_schema=False)
def payment_callback(request: Request, db: Session = Depends(get_db)):
    """بازگشت کاربر از درگاه. اعتماد فقط به verify سرور-به-سرور است، نه پارامترهای مرورگر."""
    params = dict(request.query_params)
    authority = str(params.get("Authority", ""))[:160]
    flash = {"result": "error", "checkout": ""}
    pay = db.scalar(select(MarketplacePayment).where(MarketplacePayment.provider_ref == authority)) if authority else None
    if pay:
        ck = db.get(Checkout, pay.checkout_id)
        flash["checkout"] = ck.public_id
        try:
            gw = get_gateway()
            if gw.name != pay.provider:
                raise GatewayUnavailable()
            if ck.status == "paid":
                flash["result"] = "paid"
            else:
                res = gw.verify(provider_ref=pay.provider_ref, amount_minor=pay.amount_minor, params=params)
                if res.paid:
                    outcome = order_svc.finalize_paid(db, ck, provider_ref=pay.provider_ref, txn_ref=res.txn_ref)
                    flash["result"] = "paid" if outcome != "paid_unfulfillable" else "unfulfillable"
                else:
                    order_svc.fail_checkout(db, ck, "failed")
                    flash["result"] = "failed"
        except GatewayUnavailable:
            flash["result"] = "pending"  # تأیید بعداً با دکمهٔ «بررسی دوباره» انجام می‌شود
    request.session["mp_flash"] = flash
    return RedirectResponse(url="/#m:marketplace", status_code=303)


# ───────────────────────── سفارش‌های مشتری ─────────────────────────

@router.get("/orders/mine")
def customer_orders(user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    order_svc.expire_stale_checkouts(db)
    rows = db.scalars(select(VendorOrder).where(VendorOrder.customer_id == user.id)
                      .order_by(VendorOrder.created_at.desc()).limit(100)).all()
    items = _items_of(db, [o.id for o in rows])
    cks = {c.id: c.public_id for c in db.scalars(select(Checkout).where(Checkout.id.in_({o.checkout_id for o in rows} or {0})))}
    return [{**_order_summary(o, items.get(o.id, [])), "checkout_id": cks.get(o.checkout_id, "")} for o in rows]


@router.get("/orders/{order_id}")
def order_detail(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db), _=mod):
    o = db.get(VendorOrder, order_id)
    if not o or (o.customer_id != user.id and o.vendor_id != user.id and user.role != OWNER):
        raise HTTPException(404, "سفارش یافت نشد")
    items = _items_of(db, [o.id]).get(o.id, [])
    paid = o.payment_status == "paid" and o.status not in ("cancelled", "refunded", "refund_required")
    ship = db.scalar(select(ShippingRecord).where(ShippingRecord.order_id == o.id))
    return {**_order_summary(o, items), "shipping_address": o.shipping_snapshot or {}, "note": o.customer_note,
            "shipping": {"carrier": ship.carrier, "tracking_code": ship.tracking_code, "status": ship.status} if ship else None,
            "items": [_item_dict(i, reveal_delivery=paid) for i in items]}


# ───────────────────────── سفارش‌های فروشنده ─────────────────────────

@router.get("/vendor/orders")
def vendor_orders(status: str | None = Query(None, max_length=24), page: int = Query(1, ge=1),
                  user: User = Depends(require_vendor("can_manage_orders")), db: Session = Depends(get_db), _=mod):
    stmt = select(VendorOrder).where(VendorOrder.vendor_id == user.id, VendorOrder.status != "pending_payment")
    if status:
        stmt = stmt.where(VendorOrder.status == status)
    rows = db.scalars(stmt.order_by(VendorOrder.created_at.desc()).offset((page - 1) * 50).limit(50)).all()
    items = _items_of(db, [o.id for o in rows])
    out = []
    for o in rows:
        ship = o.shipping_snapshot or {}
        out.append({**_order_summary(o, items.get(o.id, [])), "customer_name": ship.get("full_name", ""),
                    "items": [_item_dict(i, reveal_delivery=False) for i in items.get(o.id, [])]})
    return out


@router.get("/vendor/orders/{order_id}")
def vendor_order_detail(order_id: int, user: User = Depends(require_vendor("can_manage_orders")),
                        db: Session = Depends(get_db), _=mod):
    o = db.scalar(select(VendorOrder).where(VendorOrder.id == order_id, VendorOrder.vendor_id == user.id))
    if not o or o.status == "pending_payment":
        raise HTTPException(404, "سفارش یافت نشد")
    items = _items_of(db, [o.id]).get(o.id, [])
    ship = db.scalar(select(ShippingRecord).where(ShippingRecord.order_id == o.id))
    return {**_order_summary(o, items), "shipping_address": o.shipping_snapshot or {}, "note": o.customer_note,
            "shipping": {"carrier": ship.carrier, "tracking_code": ship.tracking_code, "status": ship.status} if ship else None,
            "items": [_item_dict(i) for i in items]}


@router.patch("/vendor/orders/{order_id}/status")
def vendor_update_order_status(order_id: int, request: Request,
                               status: str = Query(pattern="^(processing|shipped|delivered|completed)$"),
                               user: User = Depends(require_vendor("can_manage_orders")), db: Session = Depends(get_db), _=mod):
    o = db.scalar(select(VendorOrder).where(VendorOrder.id == order_id, VendorOrder.vendor_id == user.id).with_for_update())
    if not o:
        raise HTTPException(404, "سفارش یافت نشد")
    items = _items_of(db, [o.id]).get(o.id, [])
    has_physical = any(i.product_type == "physical" for i in items)
    allowed = {"paid": {"processing"}, "processing": {"shipped", "delivered"}, "shipped": {"delivered"}, "delivered": {"completed"}}
    if not has_physical:  # کالای دیجیتال/خدمت: ارسال فیزیکی ندارد
        allowed["paid"] = {"processing", "delivered"}
        allowed["processing"] = {"delivered"}
    if o.payment_status != "paid" or status not in allowed.get(o.status, set()):
        raise HTTPException(409, "تغییر وضعیت سفارش مجاز نیست")
    o.status = status
    order_svc._notify(db, o.customer_id, "به‌روزرسانی سفارش", f"سفارش {o.order_number}: {STATUS_LABELS.get(status, status)}")
    audit(db, user, "marketplace.order.status", str(o.id), {"status": status}, request)
    db.commit()
    return {"status": o.status}


# ───────────────────────── آمار فروشنده ─────────────────────────

def _vendor_scope(db: Session, user: User, store_id: int | None):
    if store_id is not None:
        store_for_vendor(db, store_id, user)  # 404 برای فروشگاه دیگران
    p = vendor_profile(db, user.id)
    return bool(p and p.can_view_finances)


@router.get("/vendor/stats")
def vendor_stats(days: int = Query(30, ge=1, le=365), store_id: int | None = None,
                 user: User = Depends(require_vendor()), db: Session = Depends(get_db), _=mod):
    finance = _vendor_scope(db, user, store_id)
    return stats_svc.overview(db, vendor_id=user.id, store_id=store_id, days=days, finance=finance)


@router.get("/vendor/stats/products")
def vendor_product_stats(days: int = Query(30, ge=1, le=365), store_id: int | None = None,
                         sort: str = Query("units", pattern="^(units|revenue|orders|customers)$"),
                         user: User = Depends(require_vendor()), db: Session = Depends(get_db), _=mod):
    finance = _vendor_scope(db, user, store_id)
    return stats_svc.product_stats(db, vendor_id=user.id, store_id=store_id, days=days, finance=finance, sort=sort)


CSV_COLUMNS = [("product_id", "شناسه"), ("name", "محصول"), ("store_name", "فروشگاه"), ("status", "وضعیت"),
               ("stock_qty", "موجودی"), ("final_price_minor", "قیمت نهایی"), ("orders", "تعداد سفارش"),
               ("units", "تعداد فروش"), ("customers", "تعداد خریدار"), ("gross_minor", "فروش ناخالص"),
               ("discount_minor", "تخفیف داده‌شده"), ("commission_minor", "کمیسیون"), ("net_minor", "سهم خالص فروشنده"),
               ("last_sale_at", "آخرین فروش")]


def _csv(rows: list[dict], name: str) -> Response:
    return Response(stats_svc.to_csv(rows, CSV_COLUMNS), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/vendor/stats/products.csv")
def vendor_product_stats_csv(days: int = Query(30, ge=1, le=365), store_id: int | None = None,
                             user: User = Depends(require_vendor()), db: Session = Depends(get_db), _=mod):
    finance = _vendor_scope(db, user, store_id)
    return _csv(stats_svc.product_stats(db, vendor_id=user.id, store_id=store_id, days=days, finance=finance), "my-product-sales.csv")


@router.get("/vendor/stats/products/{product_id}")
def vendor_one_product_stats(product_id: int, days: int = Query(30, ge=1, le=365),
                             user: User = Depends(require_vendor()), db: Session = Depends(get_db), _=mod):
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(404, "محصول یافت نشد")
    store_for_vendor(db, p.store_id, user)
    finance = _vendor_scope(db, user, None)
    return {"product_id": p.id, "name": p.name, **stats_svc.product_detail(db, p.id, days=days, finance=finance)}


# ───────────────────────── آمار و سفارش‌ها برای مالک ─────────────────────────

@router.get("/admin/stats")
def admin_stats(days: int = Query(30, ge=1, le=365), owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return stats_svc.platform_overview(db, days=days)


@router.get("/admin/stats/vendors")
def admin_vendor_stats(days: int = Query(30, ge=1, le=365), owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return stats_svc.vendor_leaderboard(db, days=days)


@router.get("/admin/stats/products")
def admin_product_stats(days: int = Query(30, ge=1, le=365), vendor_id: int | None = None, store_id: int | None = None,
                        sort: str = Query("units", pattern="^(units|revenue|orders|customers)$"),
                        owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return stats_svc.product_stats(db, vendor_id=vendor_id, store_id=store_id, days=days, finance=True, sort=sort)


@router.get("/admin/stats/products.csv")
def admin_product_stats_csv(days: int = Query(30, ge=1, le=365), vendor_id: int | None = None, store_id: int | None = None,
                            owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return _csv(stats_svc.product_stats(db, vendor_id=vendor_id, store_id=store_id, days=days, finance=True), "product-sales.csv")


@router.get("/admin/orders")
def admin_orders(status: str | None = Query(None, max_length=24), vendor_id: int | None = None, page: int = Query(1, ge=1),
                 owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    stmt = select(VendorOrder)
    if status:
        stmt = stmt.where(VendorOrder.status == status)
    if vendor_id is not None:
        stmt = stmt.where(VendorOrder.vendor_id == vendor_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(VendorOrder.created_at.desc()).offset((page - 1) * 50).limit(50)).all()
    items = _items_of(db, [o.id for o in rows])
    return {"total": total, "items": [{**_order_summary(o, items.get(o.id, [])), "vendor_id": o.vendor_id,
                                       "customer_id": o.customer_id} for o in rows]}


@router.post("/admin/maintenance/expire-checkouts")
def admin_expire_checkouts(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return {"expired": order_svc.expire_stale_checkouts(db)}
