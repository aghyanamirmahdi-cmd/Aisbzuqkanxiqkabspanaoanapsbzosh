"""دریافت فایل ادمین: ثبت منبع، کپی ربات به آرشیو اصلی، ساخت job."""
from . import catalog


def ingest(conn, actor, folder_id, title, file_name, mime, size, key, chat_id, copy, tags=""):
    """copy(marker) فایل را به آرشیو اصلی کپی می‌کند و آیدی پیام را برمی‌گرداند."""
    if conn.execute("SELECT 1 FROM ingestion_jobs WHERE idempotency_key=?", (key,)).fetchone():
        return None
    rid = catalog.add_resource(conn, actor, folder_id, title[:200], file_name[:200],
                               mime_type=mime, size_bytes=size, tags=tags)
    uid = conn.execute("SELECT uuid FROM resources WHERE id=?", (rid,)).fetchone()[0]
    try:
        message_id = copy(f"swmc:{uid}")
    except Exception:
        with conn:
            conn.execute("UPDATE resources SET deleted_at=CURRENT_TIMESTAMP WHERE id=?", (rid,))
        raise
    with conn:
        conn.execute("INSERT INTO archive_objects(resource_id,role,chat_id,message_id,status) "
                     "VALUES(?,'primary',?,?,'saved')", (rid, chat_id, message_id))
        conn.execute("INSERT INTO ingestion_jobs(idempotency_key,resource_id,state) VALUES(?,?,'PENDING_ARCHIVE')",
                     (key, rid))
    catalog.set_rights(conn, 0, rid, catalog.DEFAULT_RIGHTS)
    return rid
