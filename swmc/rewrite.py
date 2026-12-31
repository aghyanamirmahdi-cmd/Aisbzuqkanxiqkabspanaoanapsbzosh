"""بازنویسی پیام‌های قدیمیِ رویداد و مانیفست به قالب تازه، آرام و قابل ازسرگیری.

JSON از خود پیام برداشته می‌شود و دست نمی‌خورد. جای پیشرفت در settings است؛ قطع شدن وسط کار
فقط همان پیام را دوباره بررسی می‌کند.
"""
import json
import logging

from . import events

log = logging.getLogger("swmc.rewrite")
BLOCKED = ("MessageEditTimeExpiredError", "ChatAdminRequiredError", "MessageAuthorRequiredError",
           "ChatWriteForbiddenError")
GONE = ("MessageIdInvalidError", "MessageNotModifiedError")
RETRY = 3600


class Blocked(Exception):
    """تلگرام اجازهٔ ویرایش نمی‌دهد؛ جای پیشرفت جلو نمی‌رود."""
    seconds = RETRY


def _get(conn, key):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return int(row[0]) if row else None


def _set(conn, key, value):
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, str(value)))


def _cutoff(conn, kind) -> int:
    """فقط پیام‌هایی که پیش از این نسخه ساخته شده‌اند."""
    value = _get(conn, f"rewrite_{kind}_end")
    if value is None:
        table, column = ("audit_logs", "id") if kind == "event" else ("resources", "id")
        value = conn.execute(f"SELECT COALESCE(MAX({column}),0) FROM {table}").fetchone()[0]
        _set(conn, f"rewrite_{kind}_end", value)
    return value


_QUERY = {
    "event": "SELECT audit_id,message_id FROM event_outbox WHERE chat_id=? AND audit_id>? AND audit_id<=? "
             "ORDER BY audit_id",
    "manifest": "SELECT resource_id,manifest_message_id FROM archive_objects WHERE chat_id=? AND resource_id>? "
                "AND resource_id<=? AND manifest_message_id IS NOT NULL ORDER BY resource_id",
}


def _todo(conn, chats):
    for kind, query in _QUERY.items():
        end = _cutoff(conn, kind)
        for chat in chats:
            done = _get(conn, f"rewrite_{kind}:{chat}") or 0
            for number, message_id in conn.execute(query, (chat, done, end)).fetchall():
                yield kind, chat, number, message_id


def left(conn, chats) -> int:
    return sum(1 for _ in _todo(conn, chats))


def _new_form(conn, text):
    """(متن، entities) برای پیام قدیمی؛ None اگر لازم نیست."""
    if not text.startswith(("swmc-event:", "swmc-manifest:")):
        return None
    parsed = events.parse(text)
    if not parsed:
        return None
    marker, payload = parsed
    try:
        data = json.loads(payload)
        if marker.startswith("swmc-event:"):
            header = events.describe(conn, data["action"], data["target"], data["details"])
        else:
            path = " › ".join(data.get("category_path") or [])
            header = f"📄 {data['title'][:100]}" + (f"\n📁 {path}" if path else "")
    except (ValueError, KeyError, TypeError):
        return None
    return events.compose(header, marker, payload)


async def step(conn, client, chats, limit=2):
    """حداکثر limit ویرایش. FloodWait و خطای شبکه به فراخواننده می‌رسند."""
    edited = 0
    for kind, chat, number, message_id in _todo(conn, chats):
        message = await client.get_messages(chat, ids=message_id)
        form = _new_form(conn, message.message or "") if message else None
        if form:
            try:
                await client.edit_message(chat, message_id, form[0], formatting_entities=form[1],
                                          parse_mode=None, link_preview=False)
            except Exception as error:
                if type(error).__name__ in BLOCKED:
                    log.error("ویرایش پیام قدیمی ممکن نیست (%s)؛ اکانت آرشیو را ادمین کنید",
                              type(error).__name__)
                    raise Blocked(type(error).__name__) from error
                if type(error).__name__ not in GONE:
                    raise
            edited += 1
        _set(conn, f"rewrite_{kind}:{chat}", number)
        if edited >= limit:
            break
    return edited
