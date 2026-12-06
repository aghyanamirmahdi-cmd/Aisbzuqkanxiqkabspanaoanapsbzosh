"""نرمال‌سازی فیلدهای کتاب‌شناختی. بدون وابستگی به فریم‌ورک (قابل تست مستقل)."""
import html
import re
import unicodedata
from datetime import date

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\f\v    ]+")
_DOI_RE = re.compile(r"(10\.\d{4,9}/[^\s\"<>]+)", re.I)
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(s, keep_newlines: bool = True) -> str:
    """حذف تگ‌های HTML/کنترل‌کاراکترها و یکسان‌سازی فاصله‌ها؛ Unicode و علائم حفظ می‌شوند."""
    if s is None:
        return ""
    s = str(s)
    s = html.unescape(_TAG.sub("", s))
    s = _CTRL.sub("", s)
    lines = [_WS.sub(" ", ln).strip() for ln in s.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    if keep_newlines:
        out = "\n".join(lines)
        return re.sub(r"\n{3,}", "\n\n", out).strip()
    return " ".join(x for x in lines if x).strip()


def normalize_doi(v) -> str | None:
    if not v:
        return None
    s = html.unescape(str(v)).strip()
    m = _DOI_RE.search(s)
    if not m:
        return None
    d = m.group(1).rstrip(".,;]}>\"'")
    while d.endswith(")") and d.count(")") > d.count("("):   # پرانتز نامتوازن انتهایی حذف می‌شود
        d = d[:-1].rstrip(".,;")
    return d.lower() or None


def normalize_pmid(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    m = re.search(r"\d{1,9}", s)
    return m.group(0) if m else None  # رشته؛ صفرهای ابتدایی حفظ می‌شوند


def normalize_pmcid(v) -> str | None:
    if not v:
        return None
    m = re.search(r"(?:PMC)?\s*(\d{3,10})", str(v), re.I)
    return "PMC" + m.group(1) if m else None


def normalize_title(t) -> str:
    """کلید مقایسه: lowercase، حذف نقطه‌گذاری و فاصله‌های اضافه (برای dedup؛ نه برای نمایش)."""
    if not t:
        return ""
    t = unicodedata.normalize("NFKC", clean_text(t, keep_newlines=False)).casefold()
    t = re.sub(r"[^\w\s]", " ", t, flags=re.UNICODE).replace("_", " ")
    return _WS.sub(" ", t).strip()


def first_author_key(authors) -> str:
    if not authors:
        return ""
    a = authors[0]
    a = a if isinstance(a, str) else str(a)
    surname = a.split(",")[0] if "," in a else (a.split()[0] if a.split() else "")
    return normalize_title(surname)


def parse_year(v, warnings: list | None = None) -> int | None:
    """سال معتبر 1500..(سال جاری+1) یا None (با ثبت هشدار)."""
    if v in (None, ""):
        return None
    m = re.search(r"(?<!\d)(1[5-9]\d{2}|20\d{2}|21\d{2})(?!\d)", str(v))
    y = int(m.group(1)) if m else None
    if y is None or y < 1500 or y > date.today().year + 1:
        if warnings is not None:
            warnings.append(f"invalid_year:{str(v)[:30]}")
        return None
    return y


def split_keywords(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, (list, tuple)):
        items = [str(x) for x in v]
    else:
        items = re.split(r"[;\n|،]|,(?!\s*\d)", str(v))
    out, seen = [], set()
    for k in items:
        k = clean_text(k, keep_newlines=False)
        if k and k.casefold() not in seen:
            seen.add(k.casefold())
            out.append(k)
    return out


STD_FIELDS = ("title", "abstract", "authors", "journal", "publication_year", "publication_date", "doi", "pmid",
              "pmcid", "url", "keywords", "publication_type", "language", "volume", "issue", "pages",
              "affiliations", "source_database")


def finalize_record(r: dict) -> dict:
    """تبدیل رکورد خام parser به رکورد استاندارد. هشدارها در r['_warnings'] جمع می‌شوند."""
    w: list[str] = list(r.get("_warnings", []))
    out = {
        "title": clean_text(r.get("title"), keep_newlines=False),
        "abstract": clean_text(r.get("abstract")),
        "authors": [clean_text(a, keep_newlines=False) for a in (r.get("authors") or []) if clean_text(a)],
        "journal": clean_text(r.get("journal"), keep_newlines=False),
        "publication_date": clean_text(r.get("publication_date"), keep_newlines=False),
        "doi": normalize_doi(r.get("doi")),
        "pmid": normalize_pmid(r.get("pmid")),
        "pmcid": normalize_pmcid(r.get("pmcid")),
        "url": (r.get("url") or "").strip()[:1000] if str(r.get("url") or "").lower().startswith(("http://", "https://")) else "",
        "keywords": split_keywords(r.get("keywords")),
        "publication_type": [clean_text(x, keep_newlines=False) for x in (r.get("publication_type") or []) if clean_text(x)],
        "language": clean_text(r.get("language"), keep_newlines=False).lower()[:20],
        "volume": clean_text(r.get("volume"), keep_newlines=False)[:50],
        "issue": clean_text(r.get("issue"), keep_newlines=False)[:50],
        "pages": clean_text(r.get("pages"), keep_newlines=False)[:50],
        "affiliations": [clean_text(a, keep_newlines=False) for a in (r.get("affiliations") or []) if clean_text(a)][:100],
        "source_database": clean_text(r.get("source_database"), keep_newlines=False)[:60],
    }
    ys = r.get("publication_year") or r.get("publication_date")
    out["publication_year"] = parse_year(ys, w)
    if r.get("doi") and not out["doi"]:
        w.append("invalid_doi")
    if not out["title"]:
        w.append("missing_title")
    if not out["abstract"]:
        w.append("missing_abstract")
    out["warnings"] = w
    out["raw_record"] = r.get("raw_record")
    return out


def completeness(rec: dict) -> float:
    """نسبت فیلدهای مهم غربالگری که موجودند (۰..۱)."""
    keys = ("title", "abstract", "authors", "journal", "publication_year", "keywords", "publication_type")
    have = sum(1 for k in keys if rec.get(k))
    return round(have / len(keys), 3)
