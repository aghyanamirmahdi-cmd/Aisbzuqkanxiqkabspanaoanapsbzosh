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
    return unicodedata.normalize("NFKC", text)[:6000]


def keywords(pdf_bytes, top=30) -> str:
    words = list(_words(pdf_bytes))
    if not words:  # اسکن تصویری
        return ""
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
