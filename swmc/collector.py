"""برداشت فایل از منابعی که ادمین مجازشان را ثبت کرده. هیچ‌چیز خودکار منتشر نمی‌شود.

عضویت خودکار انجام نمی‌شود و محتوای محافظت‌شده (منع ذخیره/فوروارد) برداشته نمی‌شود.
"""
import logging
import time

from . import catalog, classify, media, tags
from .logsafe import redact

log = logging.getLogger("swmc.collector")
BATCH = 5  # پیام در هر دور برای هر منبع
NEW, ALL, LIKE = 0, 1, 2  # ستون backfill
LIKE_SCAN = 200  # پیام‌های اخیر برای یافتن لایک
LIKE_EVERY = 60  # ثانیه


def add_source(conn, actor, ref, folder_id, mode=NEW) -> int:
    ref = ref.strip().replace("https://t.me/", "@")
    if not (ref.startswith("@") and ref[1:].replace("_", "").isalnum() or
            ref.startswith("-100") and ref[1:].isdigit()):
        raise ValueError("منبع باید @username یا آیدی -100… باشد")
    catalog._path(conn, folder_id)
    with conn:
        source = conn.execute("INSERT INTO sources(ref,folder_id,backfill,added_by) VALUES(?,?,?,?)",
                              (ref, folder_id, int(mode), actor)).lastrowid
        catalog._audit(conn, actor, "source.add", str(source), ref=ref, mode=int(mode))
    return source


def remove_source(conn, actor, source_id):
    with conn:
        if not conn.execute("DELETE FROM sources WHERE id=?", (source_id,)).rowcount:
            raise LookupError("منبع پیدا نشد")
        catalog._audit(conn, actor, "source.remove", str(source_id))


def listing(conn) -> str:
    rows = conn.execute("SELECT id,ref,folder_id,error,backfill,paused,university FROM sources ORDER BY id").fetchall()
    return "\n".join(f"{i} | {r} → پوشه {f}" + (" | ❤️ فقط لایک‌شده‌ها" if m == LIKE else "") +
                     (" | ⏸ متوقف" if p else "") +
                     (f" | 🎓 {u}" if u else f" | 🎓 ؟ /sourceuni {i} نام") +
                     (f" | ⚠️ {e}" if e else "") for i, r, f, e, m, p, u in rows) or "منبعی نداریم."


def _fail(conn, source_id, reason):
    with conn:
        conn.execute("UPDATE sources SET error=? WHERE id=?", (reason[:200], source_id))


async def _caption(client, chat, message) -> str:
    """در آلبوم فقط یکی از پیام‌ها کپشن دارد."""
    group = getattr(message, "grouped_id", None)
    if message.message or not group:
        return message.message or ""
    near = await client.get_messages(chat, ids=list(range(max(1, message.id - 9), message.id + 10)))
    return next((m.message for m in near if m and m.grouped_id == group and m.message), "")


async def _import(conn, client, message, chat, chat_id, folder_id, actor, primary):
    document = message.document
    key = f"doc:{document.id}"  # بازنشر همان فایل دوباره وارد نمی‌شود
    if conn.execute("SELECT 1 FROM ingestion_jobs WHERE idempotency_key=?", (key,)).fetchone():
        return
    with conn:  # قطع قبلی بین ثبت منبع و job: رکورد نیمه‌کاره کنار گذاشته می‌شود
        conn.execute("UPDATE resources SET deleted_at=CURRENT_TIMESTAMP WHERE source_chat_id=? AND source_message_id=? "
                     "AND deleted_at IS NULL AND id NOT IN (SELECT resource_id FROM ingestion_jobs "
                     "WHERE resource_id IS NOT NULL)", (chat_id, message.id))
    name = message.file.name or f"file-{message.id}{message.file.ext or ''}"
    caption = await _caption(client, chat, message)
    found = tags.extract(caption)
    folder_id = tags.folder_for(conn, found, folder_id)
    title = tags.title_from(caption) or name
    rid = catalog.add_resource(conn, actor, folder_id, title[:200], name[:200], mime_type=message.file.mime_type,
                               size_bytes=message.file.size, source_chat_id=chat_id, source_message_id=message.id, tags=found)
    uid = conn.execute("SELECT uuid FROM resources WHERE id=?", (rid,)).fetchone()[0]
    try:
        copy = await client.send_file(primary, message.media, caption=f"swmc:{uid}")
    except Exception:
        with conn:
            conn.execute("UPDATE resources SET deleted_at=CURRENT_TIMESTAMP WHERE id=?", (rid,))
        raise
    with conn:
        conn.execute("INSERT INTO archive_objects(resource_id,role,chat_id,message_id,status) "
                     "VALUES(?,'primary',?,?,'saved')", (rid, primary, copy.id))
        conn.execute("INSERT INTO ingestion_jobs(idempotency_key,resource_id,state) VALUES(?,?,'PENDING_ARCHIVE')",
                     (key, rid))
    catalog.set_rights(conn, 0, rid, catalog.DEFAULT_RIGHTS)
    return rid


def _video(message) -> bool:
    """ویدئو، ویدئوی گرد و گیف (همه video/*)."""
    file = getattr(message, "file", None)
    return media.is_video(getattr(file, "mime_type", None), getattr(file, "name", None))


def _wanted(message) -> bool:
    return bool(message.document and not message.sticker and not getattr(message, "noforwards", False)
                and not _video(message))


def _skip_reason(message) -> str:
    """پیام متنی ساده ثبت نمی‌شود؛ فقط رسانه‌ای که برداشته نشده."""
    if getattr(message, "noforwards", False):
        return "محتوای محافظت‌شده"
    if getattr(message, "sticker", None):
        return "استیکر"
    if _video(message):
        return "ویدئو (پردازش نمی‌شود)"
    return "رسانهٔ غیرفایلی" if getattr(message, "media", None) else ""


# دیسلایک، قلب شکسته، گریه و خنده: دسته‌بندی خودکار و تحویل بدون کپشن
AUTO = ("👎", "💔", "😢", "😭", "😁", "🤣")


def _mine(message) -> list:
    """ری‌اکشن‌های خود اکانت آرشیو روی پیام."""
    results = getattr(getattr(message, "reactions", None), "results", None) or []
    return [getattr(getattr(r, "reaction", None), "emoticon", "") for r in results
            if getattr(r, "chosen_order", None) is not None]


def _liked(message) -> bool:
    return bool(_mine(message))


def _disliked(message) -> bool:
    return any(e.startswith(AUTO) for e in _mine(message))


async def _auto_file(conn, client, chat, message, rid, actor):
    """👎: پوشه از روی کل کپشن انتخاب می‌شود و فایل بدون کپشن تحویل داده می‌شود."""
    catalog._update(conn, actor, rid, "bare", 1)
    caption = await _caption(client, chat, message)
    node, found = conn.execute("SELECT node_id,tags FROM resources WHERE id=?", (rid,)).fetchone()
    if tags.folder_for(conn, found, None) is None:  # قانون هشتگ قبلاً در _import اعمال شده
        picks = classify.local(conn, rid, top=1, extra=caption)
        if picks and picks[0] != node:
            catalog.move_resource(conn, actor, rid, picks[0])


async def _collect_liked(conn, client, chat, chat_id, folder_id, actor, primary):
    recent = [m async for m in client.iter_messages(chat, limit=LIKE_SCAN)]
    albums = {m.grouped_id for m in recent if getattr(m, "grouped_id", None) and _liked(m)}
    picked = [m for m in recent[::-1] if _wanted(m) and (_liked(m) or getattr(m, "grouped_id", None) in albums)
              and not conn.execute("SELECT 1 FROM ingestion_jobs WHERE idempotency_key=?",
                                   (f"doc:{m.document.id}",)).fetchone()]
    disliked = {m.grouped_id for m in recent if getattr(m, "grouped_id", None) and _disliked(m)}
    for message in picked[:BATCH]:
        rid = await _import(conn, client, message, chat, chat_id, folder_id, actor, primary)
        if rid and (_disliked(message) or getattr(message, "grouped_id", None) in disliked):
            await _auto_file(conn, client, chat, message, rid, actor)


async def collect(conn, client, primary, scanned=None):
    sources = conn.execute("SELECT id,ref,folder_id,backfill,added_by FROM sources WHERE paused=0").fetchall()
    for source_id, ref, folder_id, backfill, actor in sources:
        try:
            chat = await client.get_entity(int(ref) if ref.startswith("-") else ref)
            if getattr(chat, "noforwards", False):
                _fail(conn, source_id, "محتوای این منبع محافظت‌شده است")
                continue
            chat_id = await client.get_peer_id(chat)
            with conn:  # برای دانشگاهِ فایل‌های این منبع
                conn.execute("UPDATE sources SET chat_id=? WHERE id=?", (chat_id, source_id))
            if backfill == LIKE:
                if scanned is not None:
                    if time.monotonic() - scanned.get(source_id, -LIKE_EVERY) < LIKE_EVERY:
                        continue
                    scanned[source_id] = time.monotonic()
                await _collect_liked(conn, client, chat, chat_id, folder_id, actor, primary)
                _fail(conn, source_id, "")
                continue
            row = conn.execute("SELECT last_message_id FROM source_checkpoints WHERE chat_id=?",
                               (chat_id,)).fetchone()
            if row is None:  # بدون backfill فقط پیام‌های تازه
                latest = [] if backfill else [m async for m in client.iter_messages(chat, limit=1)]
                row = (latest[0].id if latest else 0,)
                with conn:
                    conn.execute("INSERT INTO source_checkpoints VALUES(?,?)", (chat_id, row[0]))
            async for message in client.iter_messages(chat, min_id=row[0], reverse=True, limit=BATCH):
                if _wanted(message):
                    await _import(conn, client, message, chat, chat_id, folder_id, actor, primary)
                elif _skip_reason(message):
                    with conn:
                        conn.execute("INSERT OR IGNORE INTO skips VALUES(?,?,?)",
                                     (source_id, message.id, _skip_reason(message)))
                with conn:
                    conn.execute("UPDATE source_checkpoints SET last_message_id=? WHERE chat_id=?",
                                 (message.id, chat_id))
            _fail(conn, source_id, "")
        except Exception as error:
            if type(error).__name__ == "FloodWaitError":
                raise
            log.warning("source %s: %s", source_id, redact(error))
            _fail(conn, source_id, type(error).__name__)
