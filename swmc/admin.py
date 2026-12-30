"""داشبورد، سلامت مخازن، گزارش‌ها، حذف محتوا و تاریخچهٔ تغییرها."""
from . import catalog, meta


def stats(conn) -> dict:
    one = lambda sql: conn.execute(sql).fetchone()[0]
    live = "resources WHERE deleted_at IS NULL"
    return {
        "discovered": one(f"SELECT COUNT(*) FROM {live}"),
        "queued": one("SELECT COUNT(*) FROM ingestion_jobs WHERE state NOT IN ('VERIFIED','MANUAL_REVIEW')"),
        "complete": one("SELECT COUNT(*) FROM ingestion_jobs WHERE state='VERIFIED'"),
        "incomplete": one(f"SELECT COUNT(*) FROM {live} AND (SELECT COUNT(*) FROM archive_objects a "
                          "WHERE a.resource_id=resources.id AND a.status!='damaged')<2"),
        "failed": one("SELECT COUNT(*) FROM ingestion_jobs WHERE state='MANUAL_REVIEW'"),
        "retrying": one("SELECT COUNT(*) FROM ingestion_jobs WHERE state='RETRY_WAIT'"),
        "bytes_per_archive": dict(conn.execute(
            "SELECT a.role,COALESCE(SUM(r.size_bytes),0) FROM archive_objects a JOIN resources r "
            "ON r.id=a.resource_id WHERE a.status!='damaged' GROUP BY a.role").fetchall()),
        "bytes_added_30d": one(f"SELECT COALESCE(SUM(size_bytes),0) FROM {live} AND created_at>datetime('now','-30 days')"),
        "bytes_delivered_30d": one("SELECT COALESCE(SUM(r.size_bytes),0) FROM deliveries d JOIN resources r "
                                   "ON r.id=d.resource_id WHERE d.at>CAST(strftime('%s','now','-30 days') AS REAL)"),
        "last_integrity_check": one("SELECT MAX(checked_at) FROM checks"),
        "damaged": one("SELECT COUNT(DISTINCT resource_id) FROM archive_objects WHERE status='damaged'"),
        "rights_pending": one(f"SELECT COUNT(*) FROM {live} AND rights_status='unknown'"),
        "awaiting_category": one(f"SELECT COUNT(*) FROM {live} AND publish_status IN ('draft','review')"),
        "open_reports": one("SELECT COUNT(*) FROM reports WHERE status='open'"),
    }


LABELS = {"discovered": "منابع", "queued": "در صف", "complete": "آرشیو کامل", "incomplete": "نسخهٔ ناقص",
          "failed": "خطادار", "retrying": "در انتظار تلاش دوباره", "bytes_per_archive": "حجم هر مخزن",
          "bytes_added_30d": "رشد ۳۰ روز", "bytes_delivered_30d": "دریافت ۳۰ روز",
          "last_integrity_check": "آخرین بررسی سلامت", "damaged": "آسیب‌دیده", "rights_pending": "حقوق نامشخص",
          "awaiting_category": "در انتظار تأیید", "open_reports": "گزارش باز"}


def _mb(n):
    return f"{n / 1048576:.1f} MB"


def dashboard(conn) -> str:
    data = stats(conn)
    data["bytes_per_archive"] = "، ".join(f"{k}: {_mb(v)}" for k, v in data["bytes_per_archive"].items()) or "—"
    for key in ("bytes_added_30d", "bytes_delivered_30d"):
        data[key] = _mb(data[key])
    lines = [f"{LABELS[k]}: {'—' if v is None else v}" for k, v in data.items()]
    roots = conn.execute("SELECT id,title FROM nodes WHERE parent_id IS NULL AND deleted_at IS NULL LIMIT 20").fetchall()
    for node, title in roots:
        lines.append(f"📁 {title}: {folder_impact(conn, node)[1]}")
    return "\n".join(lines)


def folder_impact(conn, node_id) -> tuple:
    """(تعداد پوشه‌ها، تعداد منابع) زیر این پوشه، خودش هم."""
    tree = ("WITH RECURSIVE t(id) AS (SELECT ? UNION SELECT n.id FROM nodes n JOIN t ON n.parent_id=t.id) ")
    folders = conn.execute(tree + "SELECT COUNT(*) FROM t", (node_id,)).fetchone()[0]
    files = conn.execute(tree + "SELECT COUNT(*) FROM resources WHERE deleted_at IS NULL AND node_id IN t",
                         (node_id,)).fetchone()[0]
    return folders, files


def takedown(conn, actor, rid, reason):
    """درخواست صاحب حق: پنهان و ممنوع می‌شود و سابقه می‌ماند. پیام آرشیو خودکار پاک نمی‌شود."""
    # سند منع بازنشر اول ثبت می‌شود و به‌تنهایی منبع را پنهان می‌کند؛ قطع در ادامه آن را آشکار نمی‌کند
    meta.record_rights(conn, actor, rid, f"حذف به درخواست: {reason}", may_distribute=False)
    catalog.set_rights(conn, actor, rid, "prohibited")
    catalog.set_publish(conn, actor, rid, "withdrawn")


def reports(conn) -> str:
    rows = conn.execute("SELECT id,kind,resource_id,user_id,body FROM reports WHERE status='open' "
                        "ORDER BY id LIMIT 15").fetchall()
    names = {"problem": "خرابی", "request": "درخواست", "takedown": "حقوق"}
    return "\n".join(f"{i} | {names[k]} | منبع {r or '—'} | کاربر {u}\n{b[:200]}" for i, k, r, u, b in rows) \
        or "گزارش بازی نیست."


def close_report(conn, actor, report_id):
    with conn:
        if not conn.execute("UPDATE reports SET status='closed' WHERE id=? AND status='open'", (report_id,)).rowcount:
            raise LookupError("گزارش بازی با این شماره نیست")
        catalog._audit(conn, actor, "report.close", str(report_id))


def audit(conn, limit=20) -> str:
    rows = conn.execute("SELECT created_at,actor_id,action,target_uuid FROM audit_logs ORDER BY id DESC LIMIT ?",
                        (limit,)).fetchall()
    return "\n".join(f"{(at or '')[5:16]} | {a} | {act} | {t[:8]}" for at, a, act, t in rows) or "خالی است"


def set_backup_interval(conn, actor, minutes):
    if not 5 <= minutes <= 10080:
        raise ValueError("فاصلهٔ بکاپ باید ۵ تا ۱۰۰۸۰ دقیقه باشد")
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES('backup_interval_min',?)", (str(minutes),))
        catalog._audit(conn, actor, "setting.backup_interval", "settings", minutes=minutes)
