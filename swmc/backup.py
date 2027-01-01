"""Snapshot دیتابیس در گروه بکاپ و بازیابی آن.

    python -m swmc.backup restore [--force]     (ربات باید خاموش باشد)
"""
import asyncio
import gzip
import hashlib
import io
import logging
import os
import re
import sqlite3
import sys
import tempfile
import time

from . import config, db, tg_user

log = logging.getLogger("swmc.backup")
HEADER = "swmc-backup:v1"
SCAN = 500
MAX_RAW = 500 * 1024 * 1024
KEEP = 3  # از این تعداد بکاپ سالمِ آخر، کامل‌ترین انتخاب می‌شود


class NoBackup(LookupError):
    """در گروه هیچ پیام بکاپی نیست (نه این‌که خراب باشد)."""


def _score(path) -> tuple:
    """کاربران، منابع، پوشه‌ها و تاریخچهٔ تغییرها؛ حذف در این برنامه نرم است و ردیف کم نمی‌شود."""
    conn = sqlite3.connect(path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        total = sum(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                    for t in ("users", "nodes", "resources", "audit_logs") if t in tables)
    finally:
        conn.close()
    return (total,)


def has_content(conn) -> bool:
    return conn.execute("SELECT 1 FROM nodes UNION ALL SELECT 1 FROM resources LIMIT 1").fetchone() is not None


def snapshot(conn) -> bytes:
    """کپی سازگار SQLite (همراه WAL) به‌صورت gzip."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "s.db")
        copy = sqlite3.connect(path)
        conn.backup(copy)
        copy.close()
        with open(path, "rb") as f:
            return gzip.compress(f.read())


async def send(conn, client, chat_id, now=None):
    if not has_content(conn):  # بکاپ خالی هرگز روی بکاپ سالم نمی‌نشیند
        return None
    now = time.time() if now is None else now
    blob = snapshot(conn)
    digest = hashlib.sha256(blob).hexdigest()
    name = f"swmc_{int(now)}.db.gz"
    file = io.BytesIO(blob)
    file.name = name
    message = await client.send_file(chat_id, file, force_document=True, silent=True,
                                     caption=f"{HEADER}\nschema={db.version(conn)}\nsha256={digest}")
    with conn:
        conn.execute("INSERT INTO backup_runs(created_at,file_name,sha256,chat_id,message_id) VALUES(?,?,?,?,?)",
                     (str(now), name, digest, chat_id, message.id))
    return message


async def send_if_due(conn, client, chat_id, interval_sec, now=None):
    now = time.time() if now is None else now
    last = conn.execute("SELECT MAX(CAST(created_at AS REAL)) FROM backup_runs").fetchone()[0]
    if last is None or now - last >= interval_sec:
        return await send(conn, client, chat_id, now)


def _validate(raw, folder) -> str:
    path = os.path.join(folder, "r.db")
    with open(path, "wb") as f:
        f.write(raw)
    conn = sqlite3.connect(path)
    try:
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok" or not 0 < db.version(conn) <= len(db.MIGRATIONS) \
                or not has_content(conn):
            raise ValueError("دیتابیس نامعتبر")
    finally:
        conn.close()
    return path


async def restore(client, chat_id, db_path, force=False):
    """تازه‌ترین Snapshot سالم را برمی‌گرداند؛ به پیام پین‌شده متکی نیست."""
    if os.path.exists(db_path):
        current = db.connect(db_path)
        try:
            db.migrate(current)
            if has_content(current):
                if not force:
                    raise RuntimeError("دیتابیس فعلی داده دارد؛ برای جایگزینی --force بزنید")
                safety = sqlite3.connect(f"{db_path}.before-restore-{time.time_ns()}")
                current.backup(safety)
                safety.close()
        finally:
            current.close()
    folder_of_db = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(folder_of_db, exist_ok=True)
    seen, best, valid = False, None, 0
    with tempfile.TemporaryDirectory(dir=folder_of_db) as folder:
        async for message in client.iter_messages(chat_id, limit=SCAN):  # از تازه به قدیم
            match = re.fullmatch(HEADER + r"\nschema=\d+\nsha256=([0-9a-f]{64})", message.message or "")
            if not match or not message.out or message.file is None:  # فقط پیام‌های خود اکانت آرشیو
                continue
            seen = True
            blob = await client.download_media(message, file=bytes)
            if hashlib.sha256(blob).hexdigest() != match[1]:
                continue
            work = os.path.join(folder, str(message.id))
            os.mkdir(work)
            try:
                with gzip.GzipFile(fileobj=io.BytesIO(blob)) as f:
                    raw = f.read(MAX_RAW + 1)
                if len(raw) > MAX_RAW:
                    continue
                path = _validate(raw, work)
                score = _score(path)
            except (OSError, EOFError, ValueError, sqlite3.DatabaseError):
                continue
            if best is None or score > best[0]:  # در تساوی، تازه‌تر می‌ماند
                best = (score, path, message.id)
            valid += 1
            if valid == KEEP:
                break
        if best:
            for suffix in ("-wal", "-shm"):
                if os.path.exists(db_path + suffix):
                    os.remove(db_path + suffix)
            os.replace(best[1], db_path)
            return best[2]
    if not seen:
        raise NoBackup("هیچ بکاپی در گروه نیست")
    raise LookupError("بکاپ سالمی پیدا نشد")


async def restore_on_start(cfg):
    """سرور بدون دیسک: اگر دیتابیس خالی است از گروه برمی‌گرداند.

    هر خطایی غیر از «هنوز بکاپی نیست» ربات را متوقف می‌کند تا دیتابیس خالی جای داده‌ها ننشیند.
    """
    conn = db.connect(cfg.db_path)
    try:
        db.migrate(conn)
        if has_content(conn):
            return
    finally:
        conn.close()
    chat_id = cfg.chats["BACKUP_CHAT_ID"]
    if not chat_id:
        raise config.ConfigError("BACKUP_CHAT_ID تنظیم نشده است")
    client = tg_user.make_client(cfg)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("SESSION_STRING معتبر نیست؛ دوباره make_session.py را اجرا کنید")
        await client.get_dialogs()
        try:
            await restore(client, chat_id, cfg.db_path)
        except NoBackup:
            pass  # اولین اجرا
    finally:
        await client.disconnect()


async def send_if_changed(conn, client, chat_id, interval_sec, state, now=None):
    """وقتی چیزی عوض شده و از بکاپ قبلی دست‌کم interval_sec گذشته است."""
    now = time.time() if now is None else now
    mark = conn.execute("SELECT (SELECT MAX(id) FROM audit_logs), (SELECT COUNT(*) FROM users), "
                        "(SELECT COUNT(*) FROM ingestion_jobs WHERE state='VERIFIED'), "
                        "(SELECT COUNT(*) FROM reports), (SELECT COUNT(*) FROM favorites), "
                        "(SELECT COUNT(*) FROM preview_archive), (SELECT MAX(updated_at) FROM enrich), "
                        "(SELECT MAX(updated_at) FROM voice_jobs), "
                        "(SELECT COUNT(*) FROM users WHERE release=(SELECT value FROM settings WHERE key='release')), "
                        "(SELECT MAX(updated) FROM group_profiles), (SELECT COUNT(*) FROM group_learn), "
                        "(SELECT COUNT(*) FROM group_optout), "
                        # اسم دستیار، مدل و پاسخ خودکار هم باید پس از ری‌استارت بمانند
                        "(SELECT group_concat(key || '=' || value) FROM assistant_meta), "
                        "(SELECT group_concat(chat_id) FROM assistant_auto), "
                        "(SELECT group_concat(key || '=' || value) FROM settings WHERE key='ai_model')"
                        ).fetchone()
    saved = conn.execute("SELECT value FROM settings WHERE key='backup_interval_min'").fetchone()
    if saved and interval_sec:  # صفر یعنی بکاپ فوری هنگام خاموشی
        interval_sec = int(saved[0]) * 60
    if interval_sec and now < state.get("hold", 0):  # FloodWait؛ بکاپ هنگام خاموشی همیشه امتحان می‌شود
        return None
    if mark != state.get("mark") and now - state.get("at", 0) >= interval_sec:
        try:
            sent = await send(conn, client, chat_id, now)
        except Exception as error:
            state["hold"] = now + getattr(error, "seconds", 0) + 1
            raise
        state.update(mark=mark, at=now)
        return sent


async def _main(force):
    cfg = config.load()
    chat_id = cfg.chats["BACKUP_CHAT_ID"]
    if not chat_id:
        raise config.ConfigError("BACKUP_CHAT_ID تنظیم نشده است")
    client = tg_user.make_client(cfg)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("ابتدا python -m swmc.tg_user login")
        await client.get_dialogs()
        print("بازیابی شد از پیام", await restore(client, chat_id, cfg.db_path, force))
    finally:
        await client.disconnect()


if __name__ == "__main__":
    if sys.argv[1:] not in (["restore"], ["restore", "--force"]):
        sys.exit("usage: python -m swmc.backup restore [--force]")
    from dotenv import load_dotenv

    load_dotenv()
    asyncio.run(_main("--force" in sys.argv))
