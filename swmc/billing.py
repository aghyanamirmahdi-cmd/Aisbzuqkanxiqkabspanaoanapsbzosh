"""طرح‌ها و پرداخت. هیچ درگاه واقعی وصل نیست.

manual: کاربر سفارش می‌سازد و مدیر پس از دیدن واریز تأیید می‌کند.
درگاه واقعی بعداً با پیاده‌سازی verify و صدا زدن settle اضافه می‌شود.
"""
import re
import time

from . import catalog, premium


def set_plan(conn, actor, code, days, price, title):
    if not re.fullmatch(r"[a-z0-9_]{1,20}", code) or not 1 <= days <= 3650 or price < 0 or not title.strip():
        raise ValueError("طرح نامعتبر است (کد انگلیسی، روز ۱ تا ۳۶۵۰، قیمت نامنفی)")
    with conn:
        conn.execute("INSERT OR REPLACE INTO plans VALUES(?,?,?,?)", (code, days, price, title.strip()[:80]))
        catalog._audit(conn, actor, "plan.set", code, days=days, price=price, title=title.strip()[:80])


def plans(conn) -> list:
    return conn.execute("SELECT code,days,price,title FROM plans ORDER BY price").fetchall()


def order(conn, user_id, code, provider="manual") -> int:
    row = conn.execute("SELECT days,price FROM plans WHERE code=?", (code,)).fetchone()
    if not row:
        raise LookupError("این طرح وجود ندارد")
    with conn:
        old = conn.execute("SELECT id FROM payments WHERE user_id=? AND plan=? AND status='pending'",
                           (user_id, code)).fetchone()
        if old:
            return old[0]
        pid = conn.execute("INSERT INTO payments(user_id,plan,days,amount,provider,status) VALUES(?,?,?,?,?,'pending')",
                           (user_id, code, *row, provider)).lastrowid
        catalog._audit(conn, user_id, "payment.order", str(pid), plan=code)
    return pid


def settle(conn, actor, pid, status, external_id=None, now=None) -> bool:
    """paid | failed | unknown | refunded. تکرار همان رویداد اثری ندارد (False)."""
    allowed = {"paid": ("pending", "unknown"), "failed": ("pending", "unknown"),
               "unknown": ("pending",), "refunded": ("paid",)}
    if status not in allowed:
        raise ValueError("وضعیت نامعتبر")
    now = time.time() if now is None else now
    with conn:  # تغییر وضعیت و اشتراک در یک تراکنش
        marks = ",".join("?" * len(allowed[status]))
        changed = conn.execute(
            f"UPDATE payments SET status=?, external_id=COALESCE(?,external_id), updated_at=CURRENT_TIMESTAMP "
            f"WHERE id=? AND status IN ({marks})", (status, external_id, pid, *allowed[status])).rowcount
        if not changed:
            if not conn.execute("SELECT 1 FROM payments WHERE id=?", (pid,)).fetchone():
                raise LookupError("چنین پرداختی نیست")
            return False
        user, days = conn.execute("SELECT user_id,days FROM payments WHERE id=?", (pid,)).fetchone()
        if status in ("paid", "refunded"):
            current = premium.expires(conn, user)
            until = max(now, current) + days * 86400 if status == "paid" else max(0, current - days * 86400)
            conn.execute("INSERT OR REPLACE INTO entitlements VALUES(?,?)", (user, until))
            catalog._audit(conn, actor, "user.entitlement", str(user), until=until)
        catalog._audit(conn, actor, f"payment.{status}", str(pid))
    return True


def listing(conn, user_id=None) -> str:
    where, args = ("WHERE user_id=?", (user_id,)) if user_id is not None else ("", ())
    rows = conn.execute(f"SELECT id,user_id,plan,amount,status FROM payments {where} ORDER BY id DESC LIMIT 20",
                        args).fetchall()
    return "\n".join(f"{i} | کاربر {u} | {p} | {a} | {s}" for i, u, p, a, s in rows) or "پرداختی ثبت نشده."
