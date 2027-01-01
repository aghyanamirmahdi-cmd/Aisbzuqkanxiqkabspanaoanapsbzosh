"""اسم دستیار (ماندگار در دیتابیس و بکاپ) و مجوز پاسخ خودکار هر گروه."""
import re

RENAME = re.compile(r"(?:اسمت\s+از\s+این\s+به\s+بعد|از\s+این\s+به\s+بعد\s+اسمت)\s+(.+)")
TAIL = re.compile(r"\s+(?:است|هست|باشه|باشد|ه)$")
# موضوع‌های حساس حتی در حالت خودکار به تأیید مالک می‌روند
SENSITIVE = re.compile("پول|پرداخت|واریز|کارت|رمز|شماره|شکایت|اورژانس|خودکشی|مسموم|دوز|تجویز|درد دارم")


def clean(text) -> str:
    return " ".join(text.replace("ي", "ی").replace("ك", "ک").split()).lower()


def new_name(text):
    found = RENAME.search(" ".join(text.split()))
    if not found:
        return None
    name = TAIL.sub("", re.split(r"[.!،,؟?\n]", found.group(1))[0].strip(" «»\"'"))
    ok = 0 < len(name) <= 30 and len(name.split()) <= 3 and all(c.isalpha() or c in " \u200c" for c in name)
    return name if ok else None


def name(conn) -> str:
    row = conn.execute("SELECT value FROM assistant_meta WHERE key='name'").fetchone()
    return row[0] if row else ""


def rename(conn, value):
    with conn:
        conn.execute("INSERT OR REPLACE INTO assistant_meta VALUES('name',?)", (value,))


def called(conn, text) -> bool:
    mine = clean(name(conn))
    return bool(mine) and f" {mine} " in " " + " ".join(re.sub(r"[^\w\u200c]+", " ", clean(text)).split()) + " "


def auto(conn, chat_id) -> bool:
    return conn.execute("SELECT 1 FROM assistant_auto WHERE chat_id=?", (chat_id,)).fetchone() is not None


def set_auto(conn, chat_id, on):
    with conn:
        conn.execute("INSERT OR IGNORE INTO assistant_auto VALUES(?)" if on
                     else "DELETE FROM assistant_auto WHERE chat_id=?", (chat_id,))
