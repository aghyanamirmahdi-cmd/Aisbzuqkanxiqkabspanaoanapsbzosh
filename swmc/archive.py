"""Worker آرشیو. هر گام پیش از تکرار بررسی می‌شود تا ازسرگیری، کپی دوباره نسازد."""
import asyncio
import threading
import hashlib
import json
import logging
import os
import tempfile
import time

from . import subsystem_manager
from . import backup, catalog, classify, collector, db, events, integrity, links, novideo, organize, pdftext, preview, rewrite, selftest, tags, tg_user, voice
from .logsafe import redact

log = logging.getLogger("swmc.archive")
MAX_RETRIES = 6
SCAN = 300  # تعداد پیام اخیر برای یافتن کپی ثبت‌نشده


class Permanent(Exception):
    pass


def _object(conn, rid, role):
    return conn.execute("SELECT chat_id,message_id,manifest_message_id FROM archive_objects "
                        "WHERE resource_id=? AND role=?", (rid, role)).fetchone()


def _state(conn, job_id, state):
    with conn:
        conn.execute("UPDATE ingestion_jobs SET state=?, error=NULL WHERE id=?", (state, job_id))


async def _find(client, chat_id, marker):
    async for message in client.iter_messages(chat_id, limit=SCAN):
        text = message.message or ""
        if text == marker or text.startswith(marker + "\n") or (events.parse(text) or ("",))[0] == marker:
            return message
    return None


async def _file_message(client, chat_id, message_id, size):
    message = await client.get_messages(chat_id, ids=message_id)
    if message is None or message.file is None:
        raise Permanent("پیام فایل در آرشیو پیدا نشد")
    if size and message.file.size != size:
        raise Permanent("حجم فایل آرشیو با اصل یکی نیست")
    return message


def manifest(conn, rid, role, message_id) -> tuple:
    cur = conn.execute("SELECT * FROM resources WHERE id=?", (rid,))
    r = dict(zip([c[0] for c in cur.description], cur.fetchone()))
    path, node_id = [], r["node_id"]
    while node_id is not None:
        node_id, title = conn.execute("SELECT parent_id,title FROM nodes WHERE id=?", (node_id,)).fetchone()
        path.insert(0, title[:64])
    data = {"schema_version": 1, "resource_uuid": r["uuid"], "archive_role": role,
            "file_message_id": message_id, "title": r["title"], "category_path": path,
            **{k: r[k] for k in ("file_name", "mime_type", "size_bytes", "sha256",
                                 "rights_status", "created_at")}}
    header = f"📄 {r['title'][:100]}" + (f"\n📁 {' › '.join(path)}" if path else "")
    return events.compose(header, f"swmc-manifest:{r['uuid']}", json.dumps(data, ensure_ascii=False))


async def _rename(conn, client, rid, chat, source):
    """نام فایل لینک‌دار: آپلود دوباره با نام پاک و حذف پیام قبلی."""
    uid, name = conn.execute("SELECT uuid,file_name FROM resources WHERE id=?", (rid,)).fetchone()
    name = os.path.basename(links.clean_name(name).replace("\\", "_"))
    keep = [a for a in source.document.attributes if type(a).__name__ != "DocumentAttributeFilename"]
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, name)
        await client.download_media(source, file=path)
        sent = await client.send_file(chat, path, caption=f"swmc:{uid}", attributes=keep)
    with conn:
        conn.execute("UPDATE archive_objects SET message_id=? WHERE resource_id=? AND role='primary'",
                     (sent.id, rid))
    try:
        await client.delete_messages(chat, [source.id])
    except Exception as error:
        log.warning("پیام با نام قدیمی پاک نشد: %s", redact(error))
    return sent


async def _read_pdf(conn, rid, data):
    """خواندن PDF هیچ‌وقت آرشیو را متوقف نمی‌کند."""
    try:
        found = await asyncio.to_thread(pdftext.keywords, data)
    except Exception as error:
        log.warning("pdf %s: %s", rid, type(error).__name__)
        return
    if not found:
        return
    catalog._update(conn, 0, rid, "keywords", found)
    node, hashtags = conn.execute("SELECT node_id,tags FROM resources WHERE id=?", (rid,)).fetchone()
    inbox = conn.execute("SELECT 1 FROM sources WHERE folder_id=?", (node,)).fetchone()
    bare = conn.execute("SELECT bare FROM resources WHERE id=?", (rid,)).fetchone()[0]
    # فقط فایل‌های ری‌اکشنِ خودکار که هنوز در پوشهٔ منبع مانده‌اند جابه‌جا می‌شوند
    if bare and inbox and tags.folder_for(conn, hashtags, None) is None:
        picks = classify.local(conn, rid, top=1)
        if picks and picks[0] != node:
            catalog.move_resource(conn, 0, rid, picks[0])


async def process(conn, client, job_id, rid, backup_chat):
    uid, size, sha = conn.execute("SELECT uuid,size_bytes,sha256 FROM resources WHERE id=?", (rid,)).fetchone()
    if conn.execute("SELECT 1 FROM archive_objects WHERE resource_id=? AND status='damaged'", (rid,)).fetchone():
        raise Permanent("یک نسخهٔ آرشیو آسیب‌دیده است")
    chat, message_id, _ = _object(conn, rid, "primary")
    source = await _file_message(client, chat, message_id, size)
    if _object(conn, rid, "backup") is None and links.has_link(getattr(source.file, "name", None)):
        source = await _rename(conn, client, rid, chat, source)
        message_id = source.id

    if not sha:  # دانلود جریانی؛ چیزی روی دیسک ذخیره نمی‌شود
        digest = hashlib.sha256()
        is_pdf = conn.execute("SELECT mime_type FROM resources WHERE id=?", (rid,)).fetchone()[0] == "application/pdf"
        data = bytearray() if is_pdf and size and size <= pdftext.MAX_BYTES else None
        async for chunk in client.iter_download(source.media):
            digest.update(chunk)
            if data is not None:
                data.extend(chunk)
        if data is not None:
            await _read_pdf(conn, rid, bytes(data))
        with conn:
            conn.execute("UPDATE resources SET sha256=? WHERE id=?", (digest.hexdigest(), rid))

    if _object(conn, rid, "backup") is None:
        marker = f"swmc:{uid}"
        copy = await _find(client, backup_chat, marker) \
            or await client.send_file(backup_chat, source.media, caption=marker)
        with conn:
            conn.execute("INSERT INTO archive_objects(resource_id,role,chat_id,message_id,status) "
                         "VALUES(?,'backup',?,?,'saved')", (rid, backup_chat, copy.id))
    _state(conn, job_id, "BACKUP_SAVED")

    for role in ("primary", "backup"):
        chat, message_id, manifest_id = _object(conn, rid, role)
        if manifest_id is None:
            text, entities = manifest(conn, rid, role, message_id)
            sent = await _find(client, chat, f"swmc-manifest:{uid}") \
                or await client.send_message(chat, text, reply_to=message_id, formatting_entities=entities,
                                               parse_mode=None, link_preview=False, silent=True)
            with conn:
                conn.execute("UPDATE archive_objects SET manifest_message_id=? WHERE resource_id=? AND role=?",
                             (sent.id, rid, role))
    _state(conn, job_id, "MANIFEST_SAVED")

    for role in ("primary", "backup"):
        chat, message_id, manifest_id = _object(conn, rid, role)
        await _file_message(client, chat, message_id, size)
        if await client.get_messages(chat, ids=manifest_id) is None:
            raise Permanent("مانیفست پیدا نشد")
    with conn:
        conn.execute("UPDATE archive_objects SET status='verified', verified_at=CURRENT_TIMESTAMP "
                     "WHERE resource_id=?", (rid,))
    _state(conn, job_id, "VERIFIED")


async def run_due(conn, client, backup_chat, now=None, limit=None):
    """اگر تلگرام FloodWait داد، ثانیه‌های انتظار را برمی‌گرداند؛ وگرنه ۰."""
    now = time.time() if now is None else now
    jobs = conn.execute(
        "SELECT id,resource_id,retry_count FROM ingestion_jobs WHERE state NOT IN ('VERIFIED','MANUAL_REVIEW') "
        "AND (next_retry_at IS NULL OR CAST(next_retry_at AS REAL)<=?) ORDER BY id", (now,)).fetchall()
    for job_id, rid, retries in jobs[:limit]:
        try:
            await process(conn, client, job_id, rid, backup_chat)
        except Exception as error:
            flood = type(error).__name__ == "FloodWaitError"
            retries += 0 if flood else 1
            manual = isinstance(error, Permanent) or retries > MAX_RETRIES
            delay = error.seconds + 1 if flood else min(3600, 30 * 2 ** retries)
            with conn:
                conn.execute("UPDATE ingestion_jobs SET state=?,retry_count=?,next_retry_at=?,error=? WHERE id=?",
                             ("MANUAL_REVIEW" if manual else "RETRY_WAIT", retries, str(now + delay),
                              redact(f"{type(error).__name__}: {error}")[:500], job_id))
            log.warning("job %s: %s", job_id, redact(error))
            if flood:
                return error.seconds  # بقیهٔ کارها هم با همین محدودیت روبه‌رو می‌شوند
    return 0


async def send_round(conn, client, primary, backup_chat, hold, clock=time.time):
    """یک دور کوچک ارسال (یک job و چند رویداد). تا پایان FloodWait هیچ‌کدام تلاش نمی‌کنند.

    خروجی: زمانی که پیش از آن نباید دوباره ارسال کرد.
    """
    if clock() < hold:
        return hold
    wait = await run_due(conn, client, backup_chat, clock(), limit=1)
    if not wait:
        try:
            await events.publish(conn, client, [primary, backup_chat], limit=2)
        except Exception as error:
            wait = getattr(error, "seconds", 0)
            log.error("events: %s", redact(error))
    return clock() + wait + 1 if wait else 0


async def rewrite_round(conn, client, chats, hold, clock=time.time):
    if clock() < hold:
        return hold
    try:
        await rewrite.step(conn, client, chats)
    except Exception as error:
        log.warning("rewrite: %s", redact(error))
        return clock() + getattr(error, "seconds", 60) + 1
    return 0


async def until_stopped(work, stop, finish, tick=0.2):
    """work تا رسیدن فرمان توقف اجرا می‌شود؛ کارِ نیمه‌تمام لغو و سپس finish اجرا می‌شود.

    هر گام از دیتابیس و نشانهٔ پیام‌ها ازسرگرفته می‌شود، پس لغو کردن چیزی را خراب نمی‌کند.
    """
    task = asyncio.create_task(work)
    while not task.done() and not stop.is_set():
        await asyncio.wait([task], timeout=tick)
    if task.done():
        return task.result()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await finish()


STOP = threading.Event()  # خاموش شدن سرور: آخرین بکاپ و خروج


async def _serve(cfg):
    conn = db.connect(cfg.db_path)
    client = tg_user.make_client(cfg)
    await client.connect()
    if not await client.is_user_authorized():
        log.error("اکانت آرشیو وارد نشده است")
        return
    await tg_user.with_flood_wait(client.get_dialogs)
    chats = {k: v for k, v in cfg.chats.items()}
    resume_at, send_at, edit_at, scanned, saved = 0, 0, 0, {}, {}
    background = []
    archives = [chats["ARCHIVE_PRIMARY_CHAT_ID"], chats["ARCHIVE_BACKUP_CHAT_ID"]]
    async def purge():
        try:
            await novideo.purge(conn, client, [chats["ARCHIVE_PRIMARY_CHAT_ID"], chats["ARCHIVE_BACKUP_CHAT_ID"]],
                                chats["BACKUP_CHAT_ID"])
        except Exception as error:  # FloodWait یا قطعی شبکه
            log.warning("video purge: %s", redact(error))
        return time.time() + 600

    async def work():
        nonlocal resume_at, send_at, edit_at
        on = lambda: subsystem_manager.enabled(conn, "library")
        purge_at = 0
        background.append(asyncio.create_task(voice.run_forever(
            conn, client, api=(cfg.ai_key, cfg.ai_url) if cfg.ai_key else None)))
        background.append(asyncio.create_task(organize.run_forever(
            conn, client, cfg.chats["ARCHIVE_BACKUP_CHAT_ID"],
            ai=(cfg.ai_key, cfg.ai_model, cfg.ai_url) if cfg.ai_key else None,
            notify=organize.notifier(cfg.bot_token, cfg.admin_ids))))
        while True:
            if on():
                if time.time() >= purge_at:  # اگر چیزی پاک‌نشده مانده باشد (یا از بازیابی برگشته باشد)
                    purge_at = await purge()
                await selftest.serve_requests(conn, client, chats)
                await preview.serve(conn, client)
                if time.time() >= resume_at:
                    try:
                        await collector.collect(conn, client, cfg.chats["ARCHIVE_PRIMARY_CHAT_ID"], scanned)
                    except Exception as error:  # FloodWait
                        resume_at = time.time() + getattr(error, "seconds", 60)
                        log.warning("collector: %s", redact(error))
                send_at = await send_round(conn, client, cfg.chats["ARCHIVE_PRIMARY_CHAT_ID"],
                                           cfg.chats["ARCHIVE_BACKUP_CHAT_ID"], send_at)
                edit_at = await rewrite_round(conn, client, archives, edit_at)
                try:
                    await integrity.serve(conn, client)
                except Exception as error:
                    log.warning("integrity: %s", redact(error))
            try:
                await backup.send_if_changed(conn, client, cfg.chats["BACKUP_CHAT_ID"], cfg.backup_interval_min * 60, saved)
            except Exception as error:
                log.error("backup: %s", redact(error))
            for _ in range(10):  # پیش‌نمایش منتظر دور بعدی نماند
                if on():
                    await preview.serve(conn, client)
                await asyncio.sleep(1)

    async def cancel_background():
        for task in background:
            task.cancel()
        await asyncio.gather(*background, return_exceptions=True)

    async def finish():
        await cancel_background()
        await backup.send_if_changed(conn, client, cfg.chats["BACKUP_CHAT_ID"], 0, saved)

    try:
        await until_stopped(work(), STOP, finish)
    finally:
        await cancel_background()
        await client.disconnect()
        conn.close()


def serve(cfg, retry=30):
    """اگر Worker با خطایی بیفتد (قطعی شبکه و مانند آن) خودش دوباره بالا می‌آید."""
    delay = retry
    while not STOP.is_set():
        started = time.monotonic()
        try:
            asyncio.run(_serve(cfg))
            return  # توقف عادی یا اکانتِ واردنشده
        except Exception as error:
            log.error("worker آرشیو متوقف شد؛ دوباره راه می‌افتد: %s", redact(error))
        delay = retry if time.monotonic() - started > 600 else min(delay * 2, 900)
        STOP.wait(delay)
