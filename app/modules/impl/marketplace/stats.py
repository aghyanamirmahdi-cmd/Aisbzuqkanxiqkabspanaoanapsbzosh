"""آمار فروش محصولات/فروشگاه‌ها/فروشندگان.

تعریف «فروش»: ردیف‌های سفارشی که پرداخت آن تأیید شده (payment_status=paid) و سفارش لغو،
کاملاً بازپرداخت‌شده یا «نیازمند بازپرداخت» نیست. بازپرداخت جزئی در جمع فروش می‌ماند و
جداگانه در refunds_minor گزارش می‌شود (بازپرداخت به سطح هر کالا نسبت داده نمی‌شود).
روزها با ساعت تهران (UTC+3:30) دسته‌بندی می‌شوند.
"""
import csv
import io
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.users.models import User

from .models import OrderItem, Product, Refund, Store, VendorOrder
from .pricing import price_fields, rating_fields

TEHRAN = timedelta(hours=3, minutes=30)
EXCLUDED_ORDER_STATUSES = ("cancelled", "refunded", "refund_required", "pending_payment")


def window(days: int | None):
    return utcnow() - timedelta(days=days) if days else None


def _sales_rows(db: Session, *, vendor_id=None, store_id=None, product_id=None, since=None):
    stmt = (select(OrderItem.product_id, OrderItem.store_id, OrderItem.quantity, OrderItem.unit_price_minor,
                   OrderItem.discount_minor, OrderItem.line_total_minor, OrderItem.commission_minor,
                   VendorOrder.paid_at, VendorOrder.id, VendorOrder.customer_id, VendorOrder.vendor_id,
                   VendorOrder.currency)
            .join(VendorOrder, VendorOrder.id == OrderItem.order_id)
            .where(VendorOrder.payment_status == "paid", VendorOrder.paid_at.is_not(None),
                   VendorOrder.status.not_in(EXCLUDED_ORDER_STATUSES)))
    if vendor_id is not None:
        stmt = stmt.where(VendorOrder.vendor_id == vendor_id)
    if store_id is not None:
        stmt = stmt.where(OrderItem.store_id == store_id)
    if product_id is not None:
        stmt = stmt.where(OrderItem.product_id == product_id)
    if since is not None:
        stmt = stmt.where(VendorOrder.paid_at >= since)
    return db.execute(stmt).all()


def _agg(rows, finance: bool):
    orders = {r[8] for r in rows}
    customers = {r[9] for r in rows}
    units = sum(r[2] for r in rows)
    gross = sum(r[5] for r in rows)
    discount = sum(r[4] * r[2] for r in rows)
    commission = sum(r[6] for r in rows)
    last = max((r[7] for r in rows), default=None)
    return {
        "orders": len(orders), "units": units, "customers": len(customers),
        "gross_minor": gross, "discount_minor": discount,
        "avg_order_minor": gross // len(orders) if orders else 0,
        "commission_minor": commission if finance else None,
        "net_minor": gross - commission if finance else None,
        "last_sale_at": last.isoformat() if last else None,
    }


def _refunds(db: Session, *, vendor_id=None, since=None) -> int:
    stmt = select(func.coalesce(func.sum(Refund.amount_minor), 0)).join(VendorOrder, VendorOrder.id == Refund.order_id).where(
        Refund.status == "manual_refunded")
    if vendor_id is not None:
        stmt = stmt.where(VendorOrder.vendor_id == vendor_id)
    if since is not None:
        stmt = stmt.where(Refund.reviewed_at >= since)
    return int(db.scalar(stmt) or 0)


def _series(rows, days: int):
    days = max(1, min(days or 30, 365))
    today = (utcnow() + TEHRAN).date()
    buckets = {(today - timedelta(days=i)).isoformat(): {"orders": set(), "units": 0, "gross_minor": 0} for i in range(days - 1, -1, -1)}
    for r in rows:
        d = (r[7] + TEHRAN).date().isoformat()
        b = buckets.get(d)
        if b is None:
            continue
        b["orders"].add(r[8]); b["units"] += r[2]; b["gross_minor"] += r[5]
    return [{"date": d, "orders": len(b["orders"]), "units": b["units"], "gross_minor": b["gross_minor"]} for d, b in buckets.items()]


def overview(db: Session, *, vendor_id=None, store_id=None, days: int = 30, finance: bool = True) -> dict:
    since = window(days)
    rows = _sales_rows(db, vendor_id=vendor_id, store_id=store_id, since=since)
    out = _agg(rows, finance)
    out["refunds_minor"] = _refunds(db, vendor_id=vendor_id, since=since)
    out["days"] = days
    out["series"] = _series(rows, days)
    out["top_products"] = product_stats(db, vendor_id=vendor_id, store_id=store_id, days=days, finance=finance,
                                        include_zero=False)[:5]
    currencies = sorted({r[11] for r in rows})
    out["currency"] = currencies[0] if currencies else "IRR"
    out["mixed_currencies"] = len(currencies) > 1
    return out


def product_stats(db: Session, *, vendor_id=None, store_id=None, days: int = 30, finance: bool = True,
                  include_zero: bool = True, sort: str = "units") -> list[dict]:
    since = window(days)
    rows = _sales_rows(db, vendor_id=vendor_id, store_id=store_id, since=since)
    per: dict[int, list] = {}
    for r in rows:
        per.setdefault(r[0], []).append(r)
    stmt = select(Product, Store).join(Store, Store.id == Product.store_id)
    if vendor_id is not None:
        stmt = stmt.where(Store.vendor_id == vendor_id)
    if store_id is not None:
        stmt = stmt.where(Store.id == store_id)
    prods = {p.id: (p, s) for p, s in db.execute(stmt).all()}
    now = utcnow()
    out = []
    for pid, (p, s) in prods.items():
        agg = _agg(per.get(pid, []), finance)
        if not include_zero and agg["units"] == 0:
            continue
        out.append({"product_id": pid, "name": p.name, "store_id": s.id, "store_name": s.name, "vendor_id": s.vendor_id,
                    "status": p.status, "stock_qty": p.stock_qty, "product_type": p.product_type,
                    **price_fields(p, now), "image": p.main_image_key, **rating_fields(p), **agg})
    keymap = {"units": "units", "revenue": "gross_minor", "orders": "orders", "customers": "customers"}
    k = keymap.get(sort, "units")
    out.sort(key=lambda x: (x[k], x["gross_minor"]), reverse=True)
    return out


def product_detail(db: Session, product_id: int, *, days: int = 30, finance: bool = True) -> dict:
    since = window(days)
    rows = _sales_rows(db, product_id=product_id, since=since)
    out = _agg(rows, finance)
    out["days"] = days
    out["series"] = _series(rows, days)
    return out


def vendor_leaderboard(db: Session, *, days: int = 30) -> list[dict]:
    since = window(days)
    rows = _sales_rows(db, since=since)
    per: dict[int, list] = {}
    for r in rows:
        per.setdefault(r[10], []).append(r)
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(list(per) or [0])))}
    stores = {vid: db.scalar(select(func.count(Store.id)).where(Store.vendor_id == vid)) or 0 for vid in per}
    out = []
    for vid, rs in per.items():
        u = users.get(vid)
        out.append({"vendor_id": vid, "name": u.name if u else "", "email": u.email if u else "", "stores": stores[vid],
                    **_agg(rs, True)})
    out.sort(key=lambda x: x["gross_minor"], reverse=True)
    return out


def platform_overview(db: Session, *, days: int = 30) -> dict:
    out = overview(db, days=days, finance=True)
    out["vendors"] = vendor_leaderboard(db, days=days)[:10]
    return out


def to_csv(rows: list[dict], columns: list[tuple[str, str]]) -> str:
    buf = io.StringIO()
    buf.write("\ufeff")  # برای باز شدن درست فارسی در Excel
    w = csv.writer(buf)
    w.writerow([label for _, label in columns])
    for r in rows:
        w.writerow([_safe(r.get(key)) for key, _ in columns])
    return buf.getvalue()


def _safe(v):
    if v is None:
        return ""
    s = str(v)
    # جلوگیری از CSV/Formula injection در Excel
    return "'" + s if s[:1] in ("=", "+", "-", "@") and not s.lstrip("-").isdigit() else s
