"""حذف لینک و آیدی تلگرام از متن‌هایی که کاربر می‌بیند."""
import os
import re

_LINK = re.compile(
    r"(?:https?|tg)://[^\s<>()«»]+"
    r"|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"  # ایمیل
    r"|(?<![A-Za-z0-9])(?:www\.|(?:t|telegram)\.me/)[^\s<>()«»]+"
    r"|(?<![A-Za-z0-9.-])(?:[A-Za-z0-9-]+\.)+(?:com|ir|org|net|me|io|info|edu|app|xyz)(?![A-Za-z0-9])(?:/[^\s<>()«»]*)?"
    r"|@[A-Za-z][A-Za-z0-9_]{3,31}",
    re.I)


def has_link(text) -> bool:
    return bool(_LINK.search(text or ""))


def clean(text) -> str:
    if not has_link(text):
        return text or ""
    lines = []
    for line in _LINK.sub("", text).split("\n"):
        line = re.sub(r"\(\s*\)|\[\s*\]|«\s*»", "", line)
        line = " ".join(line.split()).strip(" -_|:،•▪👉🔗🆔")
        if line:
            lines.append(line)
    return "\n".join(lines)


def clean_name(name) -> str:
    stem, ext = os.path.splitext(name or "")
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,5}", ext) or has_link(ext):
        stem, ext = name or "", ""
    stem = clean(stem).strip(" ._-()[]")
    return (stem or "file") + ext


def clean_existing(conn) -> int:
    """عنوان‌هایی که پیش از این قابلیت ذخیره شده‌اند."""
    from . import catalog

    changed = 0
    for rid, title in conn.execute("SELECT id,title FROM resources").fetchall():
        if has_link(title):
            catalog._update(conn, 0, rid, "title", clean(title) or "بدون عنوان")
            changed += 1
    return changed
