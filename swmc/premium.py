"""اشتراک ویژه با فعال‌سازی دستی ادمین (بدون درگاه پرداخت)."""
import time

from . import catalog


def grant(conn, actor, user_id, days, now=None) -> float:
    """days=0 لغو می‌کند. تمدید از پایان اشتراک فعلی حساب می‌شود."""
    if not 0 <= days <= 3650:
        raise ValueError("تعداد روز باید بین ۰ و ۳۶۵۰ باشد")
    now = time.time() if now is None else now
    until = max(now, expires(conn, user_id)) + days * 86400 if days else 0
    with conn:
        conn.execute("INSERT OR REPLACE INTO entitlements VALUES(?,?)", (user_id, until))
        catalog._audit(conn, actor, "user.entitlement", str(user_id), until=until)
    return until


def expires(conn, user_id) -> float:
    row = conn.execute("SELECT expires_at FROM entitlements WHERE user_id=?", (user_id,)).fetchone()
    return row[0] if row else 0


def active(conn, user_id, now=None) -> bool:
    return expires(conn, user_id) > (time.time() if now is None else now)
