"""/selftest: آزمایش مسیر واقعی تلگرام. پیام‌های آزمایشی وارد کاتالوگ نمی‌شوند و پاک می‌شوند.

کارهای اکانت آرشیو باید در Thread خود Worker اجرا شوند (یک Session، یک Client).
"""
import io
import os
import queue
import subprocess
import sys
from pathlib import Path

from . import backup, tg_user

QUEUE = queue.Queue()
ROOT = Path(__file__).resolve().parents[1]


def line(ok, name, detail=""):
    return f"{'✅' if ok else '❌'} {name}{': ' + detail if detail else ''}"


def unit_tests():
    env = {k: os.environ[k] for k in ("PATH", "HOME", "SYSTEMROOT", "TMPDIR", "TEMP") if k in os.environ}
    try:
        run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                             cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return line(False, "تست‌های داخلی", "زمان تمام شد")
    summary = [x for x in run.stderr.splitlines() if x.startswith(("Ran ", "OK", "FAILED", "ERROR:", "FAIL:"))]
    return line(run.returncode == 0, "تست‌های داخلی", " | ".join(summary)[:600])


async def account_checks(conn, client, chats, primary_id, payload):
    """primary_id پیامی است که ربات در آرشیو اصلی کپی کرده است."""
    out = []
    for key, chat in chats.items():
        status = await tg_user.check_chat(client, chat)
        out.append(line(status == "ok", f"اکانت در {key}", status))

    async def roundtrip(name, chat, data, file_name):
        sent = None
        try:
            file = io.BytesIO(data)
            file.name = file_name
            sent = await client.send_file(chat, file, force_document=True, caption="swmc-selftest")
            same = await client.download_media(sent, file=bytes) == data
            out.append(line(same, name))
        except Exception as error:
            out.append(line(False, name, type(error).__name__))
        finally:
            if sent is not None:
                await client.delete_messages(chat, [sent.id])

    try:
        message = await client.get_messages(chats["ARCHIVE_PRIMARY_CHAT_ID"], ids=primary_id)
        got = await client.download_media(message, file=bytes)
        out.append(line(got == payload, "اکانت فایل ربات را در آرشیو اصلی می‌خواند"))
    except Exception as error:
        out.append(line(False, "خواندن از آرشیو اصلی", type(error).__name__))
    await roundtrip("آرشیو پشتیبان: ارسال و دانلود", chats["ARCHIVE_BACKUP_CHAT_ID"], payload, "selftest.bin")
    await roundtrip("گروه بکاپ: Snapshot رفت‌وبرگشت", chats["BACKUP_CHAT_ID"], backup.snapshot(conn),
                    "selftest.db.gz")
    return out


async def serve_requests(conn, client, chats):
    while not QUEUE.empty():
        primary_id, payload, done = QUEUE.get()
        try:
            report = await account_checks(conn, client, chats, primary_id, payload)
        except Exception as error:
            report = [line(False, "آزمایش اکانت", type(error).__name__)]
        done(report)
