"""پیش‌نمایش PDF: چند صفحهٔ اول به‌صورت عکس.

دانلود و ساخت عکس در Thread اکانت آرشیو انجام می‌شود (Bot API فایل بزرگ دانلود نمی‌کند).
file_id عکس‌ها ذخیره می‌شود تا دفعهٔ بعد فوری ارسال شوند.
"""
import io
import json
import logging
import queue

from . import pdftext
from .logsafe import redact

log = logging.getLogger(__name__)
PAGES = 5
QUEUE = queue.Queue()


def available(conn, rid) -> bool:
    row = conn.execute("SELECT file_name,size_bytes FROM resources WHERE id=?", (rid,)).fetchone()
    return bool(row) and row[0].lower().endswith(".pdf") and (row[1] or 0) <= pdftext.MAX_BYTES


def allowed(total, locked) -> int:
    """کاربر بدون اشتراک از فایل ویژه حداکثر نیمی از صفحه‌ها را می‌بیند."""
    pages = min(PAGES, total)
    return min(pages, total // 2) if locked else pages


def cached(conn, rid):
    row = conn.execute("SELECT total,file_ids FROM previews WHERE resource_id=?", (rid,)).fetchone()
    return (row[0], json.loads(row[1])) if row else None


def remember(conn, rid, total, file_ids):
    if len(file_ids) == min(PAGES, total):  # مجموعهٔ ناقص ذخیره نمی‌شود
        with conn:
            conn.execute("INSERT OR REPLACE INTO previews VALUES(?,?,?)", (rid, total, json.dumps(file_ids)))


def render(data):
    """(عکس‌های JPEG صفحه‌های اول، تعداد کل صفحه‌ها)."""
    import pypdfium2

    pdf = pypdfium2.PdfDocument(data)
    try:
        images = []
        for number in range(min(PAGES, len(pdf))):
            page = pdf[number]
            width, height = page.get_size()
            scale = min(1100 / width, 2000 / height)  # صفحهٔ غول‌پیکر حافظه را پر نکند
            out = io.BytesIO()
            page.render(scale=scale).to_pil().convert("RGB").save(out, "JPEG", quality=80)
            images.append(out.getvalue())
        return images, len(pdf)
    finally:
        pdf.close()


async def serve(conn, client):
    """درخواست‌های صف را اجرا می‌کند؛ done(images, total) و در خطا done([], 0)."""
    while not QUEUE.empty():
        rid, done = QUEUE.get()
        images, total = [], 0
        for chat, message_id in conn.execute("SELECT chat_id,message_id FROM archive_objects WHERE resource_id=? "
                                             "ORDER BY role DESC", (rid,)).fetchall():  # primary اول
            try:
                message = await client.get_messages(chat, ids=message_id)
                if message.file.size > pdftext.MAX_BYTES:
                    break
                images, total = render(await client.download_media(message, file=bytes))
                break
            except Exception as error:
                log.warning("preview %s: %s", rid, redact(error))
        try:
            done(images, total)
        except Exception as error:
            log.warning("preview %s: %s", rid, redact(error))
