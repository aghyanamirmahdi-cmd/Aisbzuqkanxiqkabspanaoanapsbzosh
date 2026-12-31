"""پاک کردن کامل ویدئوهایی که پیش‌تر وارد شده‌اند: هر دو آرشیو، دیتابیس و بکاپ‌های قدیمی.

حذف قطعی است. کانال‌های منبع و پیام‌هایی که قبلاً برای کاربران فرستاده شده دست نمی‌خورند.
ردیف دیتابیس فقط وقتی پاک می‌شود که پیام‌های آرشیو واقعاً حذف شده باشند؛ وگرنه دوباره تلاش می‌شود.
"""
import json
import logging

from . import backup, events, media
from .logsafe import redact

log = logging.getLogger("swmc.novideo")
FLAG = "novideo_old_backups"
# جدول‌هایی با ستون resource_id (ترتیب مهم است: پیش از خود resources)
CHILDREN = ("archive_objects", "ingestion_jobs", "voice_jobs", "enrich", "preview_archive", "previews",
            "favorites", "deliveries", "reports", "checks", "search_dirty")


def pending(conn) -> list:
    return conn.execute(f"SELECT id,uuid FROM resources WHERE {media.SQL}").fetchall()


def hide(conn) -> int:
    """بلافاصله از دید کاربر و از همهٔ صف‌های پردازش خارج می‌شوند."""
    with conn:
        return conn.execute(f"UPDATE resources SET deleted_at=CURRENT_TIMESTAMP, publish_status='withdrawn' "
                            f"WHERE deleted_at IS NULL AND {media.SQL}").rowcount


def _ours(text, uid) -> bool:
    """کپی فایل، مانیفست، پیش‌نمایش یا رویدادِ همین منبع."""
    head = text.split("\n", 1)[0]
    if head == f"swmc:{uid}" or head.startswith(f"swmc-preview:{uid}:"):
        return True
    marker, payload = events.parse(text) or ("", "")
    if marker == f"swmc-manifest:{uid}":
        return True
    if marker != events.PREFIX.strip():
        return False
    try:
        return json.loads(payload).get("target") == uid
    except ValueError:
        return False


async def _messages(conn, client, rid, uid, archives) -> dict:
    """{گروه: آیدی پیام‌ها}."""
    found = {}

    def add(chat, message_id):
        if chat and message_id:
            found.setdefault(chat, set()).add(message_id)

    for chat, message_id, manifest_id in conn.execute(
            "SELECT chat_id,message_id,manifest_message_id FROM archive_objects WHERE resource_id=?", (rid,)):
        add(chat, message_id)
        add(chat, manifest_id)
    for chat, ids in conn.execute("SELECT chat_id,message_ids FROM preview_archive WHERE resource_id=?", (rid,)):
        for message_id in json.loads(ids):
            add(chat, message_id)
    for chat, message_id in conn.execute(
            "SELECT o.chat_id,o.message_id FROM event_outbox o JOIN audit_logs a ON a.id=o.audit_id "
            "WHERE a.target_uuid=?", (uid,)):
        add(chat, message_id)
    for chat in archives:  # کپی‌های ثبت‌نشده (مثلاً قطع شدن وسط کار)
        async for message in client.iter_messages(chat, search=uid):
            if _ours(message.message or "", uid):
                add(chat, message.id)
    return found


async def _delete(client, found):
    for chat, ids in found.items():
        ids = sorted(ids)
        for start in range(0, len(ids), 100):
            part = ids[start:start + 100]
            await client.delete_messages(chat, part)
            # بدون دسترسی حذف، تلگرام گاهی خطا نمی‌دهد؛ پس بررسی می‌شود
            if any(m is not None for m in await client.get_messages(chat, ids=part)):
                raise PermissionError("پیام پاک نشد؛ به اکانت آرشیو دسترسی حذف پیام بدهید")


def _forget(conn, rid, uid):
    with conn:
        for table in CHILDREN:
            conn.execute(f"DELETE FROM {table} WHERE resource_id=?", (rid,))
        conn.execute("DELETE FROM search_fts WHERE rowid=?", (rid,))
        conn.execute("DELETE FROM rights_records WHERE resource_uuid=?", (uid,))
        conn.execute("DELETE FROM event_outbox WHERE audit_id IN (SELECT id FROM audit_logs WHERE target_uuid=?)",
                     (uid,))
        conn.execute("DELETE FROM audit_logs WHERE target_uuid=?", (uid,))
        conn.execute("UPDATE resources SET supersedes_uuid='' WHERE supersedes_uuid=?", (uid,))
        conn.execute("DELETE FROM resources WHERE id=?", (rid,))
        conn.execute("INSERT OR REPLACE INTO settings VALUES(?,'1')", (FLAG,))


async def _replace_backups(conn, client, chat):
    """بکاپ‌های قدیمی ویدئوها را دارند (و بازیابی ممکن است همان‌ها را برگرداند)."""
    conn.execute("VACUUM")  # رد داده‌های پاک‌شده در فایل دیتابیس نماند
    fresh = await backup.send(conn, client, chat)
    if fresh is None:
        return
    old = [m.id async for m in client.iter_messages(chat, limit=None)
           if m.id < fresh.id and (m.message or "").startswith(backup.HEADER)]
    await _delete(client, {chat: set(old)})
    with conn:
        conn.execute("DELETE FROM backup_runs WHERE chat_id=? AND message_id<?", (chat, fresh.id))
        conn.execute("DELETE FROM settings WHERE key=?", (FLAG,))


async def purge(conn, client, archives, backup_chat) -> int:
    """تعداد ویدئوهایی که هنوز پاک نشده‌اند."""
    hide(conn)
    left = 0
    for rid, uid in pending(conn):
        try:
            await _delete(client, await _messages(conn, client, rid, uid, archives))
            _forget(conn, rid, uid)
        except Exception as error:
            if type(error).__name__ == "FloodWaitError":
                raise
            left += 1
            log.warning("video %s: %s", rid, redact(error))
    if not left and backup_chat and conn.execute("SELECT 1 FROM settings WHERE key=?", (FLAG,)).fetchone():
        await _replace_backups(conn, client, backup_chat)
    return left
