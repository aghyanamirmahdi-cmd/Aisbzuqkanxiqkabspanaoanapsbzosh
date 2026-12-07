"""قیمت‌گذاری مرکزی محصول: تخفیف دائمی + تخفیف زمان‌دار (فلش‌سیل).

اصول:
- «تخفیف مؤثر» همیشه در لحظهٔ محاسبه از روی ساعت سرور تعیین می‌شود؛ هیچ job زمان‌بندی لازم نیست.
- اگر تخفیف زمان‌دار فعال باشد، بزرگ‌ترین بین تخفیف دائمی و تخفیف زمان‌دار اعمال می‌شود (دو تخفیف جمع نمی‌شوند).
- تخفیف زمان‌دار فقط وقتی فعال است که sale_discount_minor > 0 و sale_ends_at مشخص باشد و
  sale_starts_at ≤ now < sale_ends_at (شروع خالی = از همین حالا).
- همهٔ زمان‌ها naive-UTC هستند. خروجی API با پسوند Z تا مرورگر درست آن را به زمان محلی تبدیل کند.
- این ماژول عمداً به SQLAlchemy/مدل‌ها در سطح import وابسته نیست تا منطق خالص قابل تست باشد.
"""
from datetime import datetime, timedelta, timezone

MAX_SALE_DAYS = 365


def iso_utc(dt: datetime | None) -> str | None:
    """naive-UTC → رشتهٔ ISO با Z."""
    return dt.replace(microsecond=0).isoformat() + "Z" if dt else None


def to_naive_utc(dt: datetime | None) -> datetime | None:
    """datetime ورودی (با یا بدون tz) → naive-UTC. بدون tz یعنی همین‌الان UTC فرض می‌شود."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.replace(microsecond=0)


def sale_state(p, now: datetime) -> str:
    """none | scheduled | active | expired"""
    sale = int(getattr(p, "sale_discount_minor", 0) or 0)
    ends = getattr(p, "sale_ends_at", None)
    starts = getattr(p, "sale_starts_at", None)
    if sale <= 0 or ends is None:
        return "none"
    if now >= ends:
        return "expired"
    if starts is not None and now < starts:
        return "scheduled"
    return "active"


def regular_discount(p) -> int:
    return max(0, min(int(p.discount_minor or 0), int(p.price_minor)))


def active_sale_discount(p, now: datetime) -> int:
    if sale_state(p, now) != "active":
        return 0
    return max(0, min(int(p.sale_discount_minor), int(p.price_minor)))


def effective_discount(p, now: datetime) -> int:
    return max(regular_discount(p), active_sale_discount(p, now))


def final_price(p, now: datetime) -> int:
    return int(p.price_minor) - effective_discount(p, now)


def rating_fields(p) -> dict:
    cnt = int(getattr(p, "rating_count", 0) or 0)
    total = int(getattr(p, "rating_sum", 0) or 0)
    return {"rating_count": cnt, "rating_avg": round(total / cnt, 1) if cnt else None}


def price_fields(p, now: datetime) -> dict:
    """فیلدهای قیمت برای پاسخ‌های API. discount_minor/final_price_minor همیشه مقدار مؤثر هستند."""
    reg, sale = regular_discount(p), active_sale_discount(p, now)
    eff = max(reg, sale)
    on_sale = sale > reg
    state = sale_state(p, now)
    out = {
        "price_minor": int(p.price_minor),
        "discount_minor": eff,
        "final_price_minor": int(p.price_minor) - eff,
        "regular_discount_minor": reg,
        "on_sale": on_sale,
        "sale_ends_at": iso_utc(p.sale_ends_at) if on_sale else None,
    }
    if state == "scheduled":
        out["upcoming_sale"] = {"starts_at": iso_utc(p.sale_starts_at), "ends_at": iso_utc(p.sale_ends_at),
                                "discount_minor": min(int(p.sale_discount_minor), int(p.price_minor))}
    return out


def vendor_sale_fields(p, now: datetime) -> dict:
    """فیلدهای تنظیم فروش ویژه برای ویرایش توسط فروشنده."""
    return {"sale_discount_minor": int(p.sale_discount_minor or 0), "sale_starts_at": iso_utc(p.sale_starts_at),
            "sale_ends_at": iso_utc(p.sale_ends_at), "sale_state": sale_state(p, now)}


def validate_sale(price_minor: int, sale_discount_minor: int, starts: datetime | None, ends: datetime | None,
                  now: datetime, *, require_future_end: bool) -> str | None:
    """پیام خطای فارسی یا None. تاریخ‌ها باید naive-UTC باشند."""
    if sale_discount_minor <= 0:
        return None
    if sale_discount_minor > price_minor:
        return "تخفیف زمان‌دار نمی‌تواند از قیمت بیشتر باشد"
    if ends is None:
        return "برای تخفیف زمان‌دار زمان پایان لازم است"
    if starts is not None and ends <= starts:
        return "زمان پایان تخفیف باید بعد از زمان شروع باشد"
    if require_future_end and ends <= now:
        return "زمان پایان تخفیف باید در آینده باشد"
    if ends - (starts or now) > timedelta(days=MAX_SALE_DAYS):
        return f"مدت تخفیف زمان‌دار حداکثر {MAX_SALE_DAYS} روز است"
    return None


def effective_discount_sql(now: datetime):
    """عبارت SQL معادل effective_discount (سازگار با SQLite و PostgreSQL، بدون LEAST/GREATEST)."""
    from sqlalchemy import and_, case, or_
    from .models import Product as P
    sale_active = and_(P.sale_discount_minor > 0, P.sale_ends_at.is_not(None), P.sale_ends_at > now,
                       or_(P.sale_starts_at.is_(None), P.sale_starts_at <= now))
    sale_capped = case((P.sale_discount_minor > P.price_minor, P.price_minor), else_=P.sale_discount_minor)
    sale_eff = case((sale_active, sale_capped), else_=0)
    return case((sale_eff > P.discount_minor, sale_eff), else_=P.discount_minor)


def final_price_sql(now: datetime):
    from .models import Product as P
    return P.price_minor - effective_discount_sql(now)


def on_sale_sql(now: datetime):
    from .models import Product as P
    return effective_discount_sql(now) > P.discount_minor
