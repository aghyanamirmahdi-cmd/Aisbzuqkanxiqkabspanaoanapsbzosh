"""کلیدواژه از متن PDF: کلمات بولد و درشت وزن بیشتری دارند. OCR ندارد."""
import io
import re
import statistics
import unicodedata
from collections import Counter

from .search import norm

MAX_BYTES = 50 * 1024 * 1024
MAX_PAGES = 40
STOP = set("این است برای های شود شده باشد می‌شود میشود دارد کند کرد یک که را از به در با تا بر هم نیز یا اما اگر "
           "the and for are with that this from which have has not can may into was were".split())


_COMMON = set("در از به که است را با این برای های شود باشد دارد می جزوه".split())
_RTL = re.compile("[\u0600-\u06ff\ufb50-\ufdff\ufe70-\ufefc]")


def _plain(text) -> str:
    return norm(unicodedata.normalize("NFKC", text))


def visual_order(texts) -> bool:
    """بعضی PDFها فارسی را حرف‌به‌حرف از چپ به راست می‌دهند («هوزج» به‌جای «جزوه»)."""
    normal = backward = 0
    for text in texts:
        if _RTL.search(text):
            normal += _plain(text) in _COMMON
            backward += _plain(text[::-1]) in _COMMON
    return backward > normal


def fix_line(line) -> str:
    """خط برعکس را برمی‌گرداند؛ عدد و انگلیسی دست نمی‌خورند. پیش از NFKC (برای «لا»)."""
    if not _RTL.search(line):
        return line
    return re.sub(r"[A-Za-z0-9۰-۹]+(?:[ .,:/_-]+[A-Za-z0-9۰-۹]+)*", lambda m: m[0][::-1], line[::-1])


def _words(pdf_bytes):
    import pdfplumber  # فقط برای PDF لازم است

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages[:MAX_PAGES]:
            yield from page.extract_words(extra_attrs=["fontname", "size"])
            page.flush_cache()


def head(pdf_bytes, pages=2) -> str:
    """متن صفحه‌های اول، برای شناختن استاد و موضوع."""
    import pdfplumber

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages[:pages])
    if visual_order(text.split()):
        text = "\n".join(map(fix_line, text.split("\n")))
    return unicodedata.normalize("NFKC", text)[:6000]


def repair(value, known) -> str:
    """کلیدواژه‌های برعکسِ ذخیره‌شده را درست می‌کند؛ اگر برعکس نباشند همان را برمی‌گرداند."""
    known = known | _COMMON
    tokens = value.split()
    parts = [x for t in tokens for x in t.split("_") if _RTL.search(x)]
    normal = sum(x in known for x in parts)
    if sum(x[::-1] in known for x in parts) <= normal:
        return value

    def fix(token):
        pieces = token.split("_")
        if all(x in known or not _RTL.search(x) for x in pieces):
            return token
        return "_".join(x[::-1] if _RTL.search(x) else x for x in reversed(pieces))

    return " ".join(dict.fromkeys(map(fix, tokens)))


def keywords(pdf_bytes, top=30) -> str:
    words = list(_words(pdf_bytes))
    if not words:  # اسکن تصویری
        return ""
    if visual_order(w["text"] for w in words):  # ترتیب واژه‌ها هم برعکس است
        words = [{**w, "text": fix_line(w["text"])} for w in reversed(words)]
    body = statistics.median(w["size"] for w in words)
    scores = Counter()
    previous = None
    for w in words:
        strong = re.search(r"bold|black|heavy|titr", w["fontname"], re.I) or w["size"] >= body * 1.25
        for token in re.findall(r"[^\W\d_]{3,}", norm(unicodedata.normalize("NFKC", w["text"]))):
            if token in STOP:
                previous = None
                continue
            scores[token] += 5 if strong else 1
            if strong and previous:  # ترکیب دوواژه‌ایِ تیتر
                scores[f"{previous}_{token}"] += 5
            previous = token if strong else None
    return " ".join(t for t, n in scores.most_common(top) if n > 1)
