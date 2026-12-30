"""امکانات کاربر: تاریخچهٔ دریافت، سهمیه، نشان‌شده‌ها، تازه‌ها، محبوب‌ها و گزارش‌ها."""
import time

from . import catalog, premium

DAY = 86400
HISTORY_DAYS = 90  # تاریخچهٔ دریافت بیشتر از این نگه داشته نمی‌شود
OPEN_PER_USER = 5


def record(conn, user_id, rid, now=None):
    now = time.time() if now is None else now
    with conn:
        conn.execute("DELETE FROM deliveries WHERE at<?", (now - HISTORY_DAYS * DAY,))
        conn.execute("INSERT INTO deliveries VALUES(?,?,?)", (user_id, rid, now))


def quota_left(conn, user_id, free_limit, now=None):
    """None = بدون سقف. free_limit=0 یعنی سهمیه خاموش است؛ مشترک ویژه سقف ندارد."""
    now = time.time() if now is None else now
    if not free_limit or premium.active(conn, user_id, now):
        return None
    used = conn.execute("SELECT COUNT(DISTINCT resource_id) FROM deliveries WHERE user_id=? AND at>?",
                        (user_id, now - DAY)).fetchone()[0]
    return max(0, free_limit - used)


def visible(conn, ids, limit=20) -> list:
    """(شماره، عنوان) فقط برای منابعی که همین حالا برای عموم دیده می‌شوند؛ ترتیب حفظ می‌شود."""
    out, seen = [], {}
    for rid in ids:
        row = conn.execute("SELECT node_id FROM resources WHERE id=?", (rid,)).fetchone()
        if not row:
            continue
        if row[0] not in seen:
            seen[row[0]] = dict(catalog.visible_resources(conn, row[0]))
        if rid in seen[row[0]]:
            out.append((rid, seen[row[0]][rid]))
            if len(out) == limit:
                break
    return out


def newest(conn):
    return visible(conn, [r[0] for r in conn.execute(
        "SELECT id FROM resources WHERE publish_status='published' ORDER BY id DESC")])


def popular(conn, now=None):
    since = (time.time() if now is None else now) - 30 * DAY
    return visible(conn, [r[0] for r in conn.execute(
        "SELECT resource_id FROM deliveries WHERE at>? GROUP BY resource_id "
        "ORDER BY COUNT(DISTINCT user_id) DESC, resource_id DESC", (since,))])


def favorites(conn, user_id):
    return visible(conn, [r[0] for r in conn.execute(
        "SELECT resource_id FROM favorites WHERE user_id=? ORDER BY rowid DESC", (user_id,))], 50)


def toggle_favorite(conn, user_id, rid) -> bool:
    """True = اضافه شد."""
    with conn:
        if conn.execute("DELETE FROM favorites WHERE user_id=? AND resource_id=?", (user_id, rid)).rowcount:
            return False
        if not visible(conn, [rid]):
            raise LookupError("این فایل در دسترس نیست")
        conn.execute("INSERT INTO favorites VALUES(?,?)", (user_id, rid))
    return True


def report(conn, user_id, kind, body, rid=None) -> int:
    """متن گزارش در audit نمی‌رود تا در پیام‌های رویداد آرشیو منتشر نشود."""
    body = body.strip()
    if not body or len(body) > 1000:
        raise ValueError("متن خالی یا بیش از ۱۰۰۰ نویسه است")
    if rid is not None and not visible(conn, [rid]):
        raise LookupError("این فایل در دسترس نیست")
    with conn:
        count = conn.execute("SELECT COUNT(*) FROM reports WHERE user_id=? AND status='open'", (user_id,)).fetchone()[0]
        if count >= OPEN_PER_USER:
            raise ValueError("درخواست‌های باز شما زیاد است؛ منتظر بررسی بمانید")
        return conn.execute("INSERT INTO reports(user_id,resource_id,kind,body) VALUES(?,?,?,?)",
                            (user_id, rid, kind, body)).lastrowid
