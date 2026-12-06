"""تشخیص رکورد تکراری (فریم‌ورک‌-آزاد).

ترتیب: DOI → PMID → PMCID → (عنوان نرمال + سال + نویسنده اول) → شباهت fuzzy عنوان (فقط «احتمالی»).
تکراری قطعی ادغام می‌شود (فیلدهای خالی تکمیل می‌شود، منابع حفظ می‌شود)؛ «احتمالی» هرگز خودکار حذف/ادغام نمی‌شود."""
from collections import defaultdict
from difflib import SequenceMatcher
from dataclasses import dataclass

from .normalize import first_author_key, normalize_title

CERTAIN = ("doi", "pmid", "pmcid", "title_year_author")
POSSIBLE = "possible_title"
_MIN_TOKEN = 5          # فقط توکن‌های بلند برای فهرست معکوس
_MAX_POSTING = 400      # توکن‌های بسیار رایج نادیده گرفته می‌شوند


@dataclass
class DupMatch:
    kind: str            # doi|pmid|pmcid|title_year_author|possible_title
    article_id: int
    similarity: float = 1.0

    @property
    def certain(self) -> bool:
        return self.kind in CERTAIN


def _tokens(nt: str) -> set[str]:
    return {t for t in nt.split() if len(t) >= _MIN_TOKEN}


class DedupIndex:
    """نمایه در حافظه از رکوردهای یک پروژه (۱۰ هزار رکورد = چند مگابایت)."""

    def __init__(self, fuzzy_threshold: float = 0.92):
        self.th = fuzzy_threshold
        self.doi: dict[str, int] = {}
        self.pmid: dict[str, int] = {}
        self.pmcid: dict[str, int] = {}
        self.tya: dict[tuple, int] = {}
        self.titles: dict[int, str] = {}
        self.dois: dict[int, str | None] = {}
        self.years: dict[int, int | None] = {}
        self.post: dict[str, list[int]] = defaultdict(list)

    def add(self, aid: int, rec: dict) -> None:
        nt = normalize_title(rec.get("title"))
        if rec.get("doi"):
            self.doi.setdefault(rec["doi"], aid)
        if rec.get("pmid"):
            self.pmid.setdefault(rec["pmid"], aid)
        if rec.get("pmcid"):
            self.pmcid.setdefault(rec["pmcid"], aid)
        if nt:
            self.tya.setdefault((nt, rec.get("publication_year"), first_author_key(rec.get("authors"))), aid)
            self.titles[aid] = nt
            for t in _tokens(nt):
                self.post[t].append(aid)
        self.dois[aid] = rec.get("doi")
        self.years[aid] = rec.get("publication_year")

    def find(self, rec: dict) -> DupMatch | None:
        if rec.get("doi") and rec["doi"] in self.doi:
            return DupMatch("doi", self.doi[rec["doi"]])
        if rec.get("pmid") and rec["pmid"] in self.pmid:
            return DupMatch("pmid", self.pmid[rec["pmid"]])
        if rec.get("pmcid") and rec["pmcid"] in self.pmcid:
            return DupMatch("pmcid", self.pmcid[rec["pmcid"]])
        nt = normalize_title(rec.get("title"))
        if len(nt) < 15:      # عنوان خیلی کوتاه: هیچ تطبیق عنوانی (جلوگیری از merge اشتباه)
            return None
        key = (nt, rec.get("publication_year"), first_author_key(rec.get("authors")))
        aid = self.tya.get(key)
        if aid is not None and rec.get("publication_year") is not None and key[2]:
            ed, nd = self.dois.get(aid), rec.get("doi")
            if ed and nd and ed != nd:      # DOIهای متفاوت = مقالات متفاوت؛ فقط احتمالی
                return DupMatch(POSSIBLE, aid, 1.0)
            return DupMatch("title_year_author", aid)
        return self._fuzzy(rec, nt)

    def _fuzzy(self, rec: dict, nt: str) -> DupMatch | None:
        toks = _tokens(nt)
        if len(toks) < 3:
            return None
        hits: dict[int, int] = defaultdict(int)
        for t in toks:
            lst = self.post.get(t)
            if lst and len(lst) <= _MAX_POSTING:
                for aid in lst:
                    hits[aid] += 1
        best: DupMatch | None = None
        for aid, c in hits.items():
            et = self.titles[aid]
            if c / max(len(toks), len(_tokens(et)), 1) < 0.6:
                continue
            ry, ey = rec.get("publication_year"), self.years.get(aid)
            if ry and ey and abs(ry - ey) > 1:
                continue
            ed, nd = self.dois.get(aid), rec.get("doi")
            sim = SequenceMatcher(None, nt, et, autojunk=False).ratio()
            if sim >= self.th and (best is None or sim > best.similarity):
                best = DupMatch(POSSIBLE, aid, round(sim, 4))
        return best


MERGE_FIELDS = ("title", "abstract", "journal", "doi", "pmid", "pmcid", "url", "language", "volume", "issue",
                "pages", "publication_year", "publication_date")
MERGE_LISTS = ("authors", "keywords", "publication_type", "affiliations")


def merge_missing(existing: dict, new: dict) -> list[str]:
    """فقط فیلدهای خالی رکورد موجود از رکورد جدید پر می‌شوند؛ مقدار موجود هرگز بازنویسی نمی‌شود.
    خروجی: نام فیلدهایی که تکمیل شدند."""
    changed = []
    for k in MERGE_FIELDS:
        if not existing.get(k) and new.get(k):
            existing[k] = new[k]
            changed.append(k)
    for k in MERGE_LISTS:
        if not existing.get(k) and new.get(k):
            existing[k] = list(new[k])
            changed.append(k)
    return changed
