import time


class RateLimit:
    """حداکثر limit دریافت در هر window ثانیه برای هر کاربر (در حافظه)."""

    def __init__(self, limit=10, window=60):
        self.limit, self.window, self.hits = limit, window, {}

    def allow(self, user_id, now=None) -> bool:
        now = time.monotonic() if now is None else now
        recent = [t for t in self.hits.get(user_id, []) if now - t < self.window]
        allowed = len(recent) < self.limit
        self.hits[user_id] = recent + [now] if allowed else recent
        return allowed


def report(conn, now=None) -> str:
    one = lambda sql: conn.execute(sql).fetchone()[0]
    now = time.time() if now is None else now
    last = one("SELECT MAX(CAST(created_at AS REAL)) FROM backup_runs")
    jobs = conn.execute("SELECT state,COUNT(*) FROM ingestion_jobs GROUP BY state").fetchall()
    failed = conn.execute("SELECT id,error FROM ingestion_jobs WHERE state='MANUAL_REVIEW' LIMIT 5").fetchall()
    lines = [f"کاربران: {one('SELECT COUNT(*) FROM users')}",
             f"منابع: {one('SELECT COUNT(*) FROM resources WHERE deleted_at IS NULL')}",
             "آخرین بکاپ: " + ("هنوز نداریم" if last is None else f"{int((now - last) // 60)} دقیقه پیش"),
             "صف: " + (", ".join(f"{s}={n}" for s, n in jobs) or "خالی")]
    lines += [f"job {i}: {(e or '')[:120]}  →  /retry {i}" for i, e in failed]
    return "\n".join(lines)


def retry(conn, job_id) -> bool:
    with conn:
        return conn.execute("UPDATE ingestion_jobs SET state='PENDING_ARCHIVE',retry_count=0,next_retry_at=NULL "
                            "WHERE id=? AND state='MANUAL_REVIEW'", (job_id,)).rowcount > 0
