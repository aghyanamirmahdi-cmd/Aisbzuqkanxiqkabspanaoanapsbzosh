"""فایل PDF یا Word مالک به دانش دستیار. کپشن «دانش» لازم است تا با آرشیو اشتباه نشود."""
import io
import logging
import re
import unicodedata
import zipfile
from xml.etree import ElementTree

from .. import pdftext, subsystem_manager

log = logging.getLogger("swmc.assistant")
MAX_BYTES, CHUNK, MAX_CHUNKS = 20 * 1024 * 1024, 1500, 40
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def extract(data, name) -> str:
    if name.lower().endswith(".docx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if z.getinfo("word/document.xml").file_size > MAX_BYTES:
                raise ValueError("too big")
            root = ElementTree.fromstring(z.read("word/document.xml"))
        return "\n".join("".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p"))
    if name.lower().endswith(".pdf"):
        import pdfplumber

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages[:pdftext.MAX_PAGES])
        if pdftext.visual_order(text.split()):
            text = "\n".join(map(pdftext.fix_line, text.split("\n")))
        return unicodedata.normalize("NFKC", text)
    raise ValueError("type")


def store(conn, name, text):
    """(تعداد بخش ذخیره‌شده، آیا بریده شد). بارگذاری دوبارهٔ همان نام جایگزین می‌کند."""
    text = re.sub(r"\s+", " ", text).strip()
    parts = [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)]
    with conn:
        if parts:
            remove(conn, name)
        conn.executemany("INSERT INTO assistant_knowledge(title,body) VALUES(?,?)",
                         [(f"{name} #{i}", part) for i, part in enumerate(parts[:MAX_CHUNKS], 1)])
    return min(len(parts), MAX_CHUNKS), len(parts) > MAX_CHUNKS


def remove(conn, name):
    conn.execute("DELETE FROM assistant_knowledge WHERE substr(title,1,?)=?", (len(name) + 2, f"{name} #"))


def register(bot, cfg, conn, lock):
    @bot.message_handler(content_types=["document"], chat_types=["private"],
                         func=lambda m: m.chat.type == "private" and (m.caption or "").strip() == "دانش"
                         and subsystem_manager.is_owner(cfg, m.from_user.id) and not getattr(m, "forward_date", None))
    def upload(m):
        doc = m.document
        name = (doc.file_name or "file")[:80]
        if (doc.file_size or 0) > MAX_BYTES:
            return bot.send_message(m.chat.id, "حداکثر حجم ۲۰ مگابایت است.")
        try:
            text = extract(bot.download_file(bot.get_file(doc.file_id).file_path), name)
        except Exception as error:
            log.warning("ingest: %s", type(error).__name__)
            return bot.send_message(m.chat.id, "خوانده نشد؛ فقط PDF متنی یا docx.")
        with lock:
            count, cut = store(conn, name, text)
        bot.send_message(m.chat.id, "متنی پیدا نشد (اسکن‌شده؟)." if not count else
                         f"{count} بخش ثبت شد." + (" بقیهٔ فایل جا نشد." if cut else "")
                         + f"\nحذف: /know_del {name}")
