"""Parserهای ورودی: NBIB/MEDLINE، PubMed XML، RIS، CSV، BibTeX، JSON، TXT.
خروجی هر parser: فهرست رکورد استاندارد (finalize_record) + رکورد خام امن در raw_record.
بدون وابستگی به فریم‌ورک؛ فقط stdlib."""
import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .normalize import clean_text, finalize_record

SUPPORTED = {"nbib": "nbib", "xml": "pubmed_xml", "ris": "ris", "csv": "csv", "bib": "bibtex", "json": "json", "txt": "txt"}
MAX_RAW_CHARS = 20_000


class ParseError(ValueError):
    """خطای قابل نمایش به کاربر (پیام امن، بدون مسیر/stack trace)."""


@dataclass
class ParseResult:
    format: str
    records: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)      # [{index, message}]
    encoding: str = "utf-8"
    warnings: list[str] = field(default_factory=list)


def decode_bytes(data: bytes) -> tuple[str, str, list[str]]:
    if not data or not data.strip():
        raise ParseError("فایل خالی است")
    if data.count(b"\x00") > max(8, len(data) // 100) and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ParseError("فایل متنی معتبر نیست (محتوای باینری)")
    warn: list[str] = []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16"), "utf-16", warn
        except UnicodeDecodeError:
            raise ParseError("encoding فایل نامعتبر است")
    try:
        return data.decode("utf-8-sig"), "utf-8", warn
    except UnicodeDecodeError:
        pass
    for enc in ("cp1256", "cp1252"):   # فایل‌های قدیمی فارسی/غربی
        try:
            t = data.decode(enc)
            warn.append(f"encoding_fallback:{enc}")
            return t, enc, warn
        except UnicodeDecodeError:
            continue
    raise ParseError("encoding فایل قابل تشخیص نیست؛ فایل را با UTF-8 ذخیره کنید")


def _raw(s) -> object:
    if isinstance(s, str):
        return s[:MAX_RAW_CHARS]
    try:
        t = json.dumps(s, ensure_ascii=False)
    except (TypeError, ValueError):
        return None
    return s if len(t) <= MAX_RAW_CHARS else {"truncated": True}


# ───────────── MEDLINE / NBIB ─────────────
_MEDLINE_TAG = re.compile(r"^([A-Z][A-Z0-9]{1,3})\s*-\s?(.*)$")


def _medline_blocks(text: str):
    cur: list[str] = []
    for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not ln.strip():
            if cur:
                yield cur
                cur = []
        else:
            cur.append(ln)
    if cur:
        yield cur


def _medline_fields(lines: list[str]) -> dict[str, list[str]]:
    f: dict[str, list[str]] = {}
    last = None
    for ln in lines:
        m = _MEDLINE_TAG.match(ln)
        if m and not ln.startswith("      "):
            last = m.group(1)
            f.setdefault(last, []).append(m.group(2).strip())
        elif last and ln.startswith((" ", "\t")):
            f[last][-1] += " " + ln.strip()
    return f


def parse_nbib(text: str, max_records: int) -> ParseResult:
    res = ParseResult("nbib")
    for i, blk in enumerate(_medline_blocks(text)):
        if len(res.records) + len(res.errors) >= max_records:
            raise ParseError(f"تعداد رکورد از حد مجاز ({max_records}) بیشتر است")
        try:
            f = _medline_fields(blk)
            if not f or not ({"PMID", "TI", "AB", "JT"} & f.keys()):
                res.errors.append({"index": i, "message": "رکورد MEDLINE شناخته نشد"})
                continue
            doi = None
            for tag in ("LID", "AID"):
                for v in f.get(tag, []):
                    if "[doi]" in v.lower():
                        doi = v
                        break
                if doi:
                    break
            pmc = f.get("PMC", [None])[0]
            if not pmc:
                for v in f.get("AID", []):
                    if "[pmc]" in v.lower():
                        pmc = v
            rec = {
                "title": " ".join(f.get("TI", [])), "abstract": " ".join(f.get("AB", [])),
                "authors": f.get("FAU") or f.get("AU", []),
                "journal": (f.get("JT") or f.get("TA") or [""])[0],
                "publication_date": (f.get("DP") or [""])[0], "publication_year": (f.get("DP") or [""])[0],
                "doi": doi, "pmid": (f.get("PMID") or [None])[0], "pmcid": pmc,
                "keywords": f.get("OT", []) + f.get("MH", []), "publication_type": f.get("PT", []),
                "language": (f.get("LA") or [""])[0], "volume": (f.get("VI") or [""])[0],
                "issue": (f.get("IP") or [""])[0], "pages": (f.get("PG") or [""])[0],
                "affiliations": f.get("AD", []), "source_database": "pubmed",
                "raw_record": _raw("\n".join(blk)),
            }
            if rec["pmid"]:
                rec["url"] = f"https://pubmed.ncbi.nlm.nih.gov/{rec['pmid'].strip()}/"
            res.records.append(finalize_record(rec))
        except Exception:  # خطای یک رکورد کل فایل را متوقف نمی‌کند
            res.errors.append({"index": i, "message": "خطا در خواندن رکورد"})
    return res


# ───────────── RIS ─────────────
_RIS_TAG = re.compile(r"^([A-Z][A-Z0-9])  - ?(.*)$")


def parse_ris(text: str, max_records: int) -> ParseResult:
    res = ParseResult("ris")
    cur: dict[str, list[str]] | None = None
    raw: list[str] = []
    idx = 0
    last = None

    def flush():
        nonlocal cur, raw, idx
        if cur is None:
            return
        try:
            g = lambda *ks: next((cur[k][0] for k in ks if cur.get(k)), "")  # noqa: E731
            pages = g("SP")
            if cur.get("EP"):
                pages = f"{pages}-{cur['EP'][0]}" if pages else cur["EP"][0]
            rec = {"title": g("TI", "T1"), "abstract": " ".join(cur.get("AB", []) or cur.get("N2", [])),
                   "authors": cur.get("AU", []) or cur.get("A1", []), "journal": g("JO", "JF", "T2", "JA"),
                   "publication_date": g("DA", "PY", "Y1"), "publication_year": g("PY", "Y1", "DA"),
                   "doi": g("DO"), "pmid": g("AN") if g("DB").lower() in ("pubmed", "medline") else "",
                   "url": g("UR"), "keywords": cur.get("KW", []), "publication_type": cur.get("TY", []),
                   "language": g("LA"), "volume": g("VL"), "issue": g("IS"), "pages": pages,
                   "affiliations": cur.get("AD", []), "source_database": g("DB") or "ris",
                   "raw_record": _raw("\n".join(raw))}
            if not rec["doi"] and "doi.org/" in rec["url"]:
                rec["doi"] = rec["url"]
            if re.fullmatch(r"\d{1,9}", g("C1", "ID")) and not rec["pmid"] and "pmid" in (g("N1") + g("M1")).lower():
                rec["pmid"] = g("C1", "ID")
            res.records.append(finalize_record(rec))
        except Exception:
            res.errors.append({"index": idx, "message": "خطا در خواندن رکورد"})
        idx += 1
        cur, raw = None, []

    for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = _RIS_TAG.match(ln)
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "TY":
                flush()
                if len(res.records) + len(res.errors) >= max_records:
                    raise ParseError(f"تعداد رکورد از حد مجاز ({max_records}) بیشتر است")
                cur = {}
            if cur is None:
                continue
            raw.append(ln)
            if tag == "ER":
                flush()
                last = None
                continue
            cur.setdefault(tag, []).append(val)
            last = tag
        elif cur is not None and ln.strip() and last:
            raw.append(ln)
            cur[last][-1] += " " + ln.strip()
    flush()
    return res


# ───────────── CSV ─────────────
_CSV_MAP = {
    "title": ("title", "article title", "document title", "ti", "عنوان"),
    "abstract": ("abstract", "ab", "چکیده"),
    "authors": ("authors", "author", "author(s)", "author full names", "au", "نویسندگان", "نویسنده"),
    "journal": ("journal", "journal/book", "source title", "journal title", "publication title", "so", "ژورنال", "مجله"),
    "publication_year": ("year", "publication year", "pub year", "py", "publication date", "create date", "سال"),
    "publication_date": ("publication date", "date", "pub date", "create date"),
    "doi": ("doi", "di"),
    "pmid": ("pmid", "pubmed id", "pubmed_id", "pm id"),
    "pmcid": ("pmcid", "pmc id", "pmc"),
    "url": ("url", "link", "uri"),
    "keywords": ("keywords", "author keywords", "mesh terms", "mesh", "de", "کلیدواژه", "کلیدواژه‌ها"),
    "publication_type": ("publication type", "document type", "type", "pt", "dt"),
    "language": ("language", "la", "زبان"),
    "volume": ("volume", "vl"), "issue": ("issue", "number", "is"), "pages": ("pages", "page", "pg", "start page"),
    "affiliations": ("affiliations", "affiliation", "ad", "c1"),
}


def _split_authors(v) -> list[str]:
    if isinstance(v, list):
        return [str(x) for x in v]
    s = str(v or "").strip()
    if not s:
        return []
    if ";" in s:
        parts = s.split(";")
    elif re.search(r"\s+and\s+", s):
        parts = re.split(r"\s+and\s+", s)
    elif "\n" in s:
        parts = s.split("\n")
    else:
        parts = [s] if s.count(",") <= 1 else s.split(",")
    return [p.strip() for p in parts if p.strip()]


def _map_row(row: dict, mapping: dict[str, str], raw=None) -> dict:
    rec: dict = {"raw_record": _raw(raw if raw is not None else row)}
    for std, col in mapping.items():
        v = row.get(col)
        if v in (None, ""):
            continue
        if std == "authors":
            rec[std] = _split_authors(v)
        elif std in ("affiliations", "publication_type"):
            rec[std] = _split_authors(v) if std == "affiliations" else [x.strip() for x in re.split(r"[;|]", str(v)) if x.strip()]
        else:
            rec[std] = v
    return rec


def _header_mapping(headers: list[str]) -> dict[str, str]:
    low = {h.strip().lower(): h for h in headers if h}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for std, names in _CSV_MAP.items():
        for n in names:
            if n in low and low[n] not in used:
                mapping[std] = low[n]
                used.add(low[n])
                break
    # publication_date می‌تواند ستون year را هم بگیرد
    if "publication_date" not in mapping and "publication_year" in mapping:
        mapping["publication_date"] = mapping["publication_year"]
    return mapping


def parse_csv(text: str, max_records: int) -> ParseResult:
    res = ParseResult("csv")
    csv.field_size_limit(5_000_000)
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rdr = csv.reader(io.StringIO(text, newline=""), dialect)
    try:
        headers = next(rdr)
    except StopIteration:
        raise ParseError("فایل CSV خالی است")
    except csv.Error:
        raise ParseError("ساختار CSV نامعتبر است")
    mapping = _header_mapping(headers)
    if "title" not in mapping and "abstract" not in mapping and "doi" not in mapping and "pmid" not in mapping:
        raise ParseError("ستون‌های شناخته‌شده (Title/Abstract/DOI/PMID) در CSV پیدا نشد")
    pos = {h: i for i, h in enumerate(headers)}
    try:
        for i, row in enumerate(rdr):
            if not any(c.strip() for c in row):
                continue
            if len(res.records) + len(res.errors) >= max_records:
                raise ParseError(f"تعداد رکورد از حد مجاز ({max_records}) بیشتر است")
            try:
                d = {h: (row[j] if j < len(row) else "") for h, j in pos.items()}
                rec = _map_row(d, mapping)
                rec.setdefault("source_database", "csv")
                res.records.append(finalize_record(rec))
            except Exception:
                res.errors.append({"index": i, "message": "خطا در خواندن ردیف"})
    except csv.Error:
        res.errors.append({"index": -1, "message": "بخشی از CSV قابل خواندن نبود"})
    return res


# ───────────── BibTeX ─────────────
def _bib_entries(text: str):
    i, n = 0, len(text)
    while True:
        i = text.find("@", i)
        if i < 0:
            return
        m = re.compile(r"@(\w+)\s*[{(]").match(text, i)
        if not m:
            i += 1
            continue
        etype = m.group(1).lower()
        j = m.end()
        depth, k = 1, j
        while k < n and depth:
            c = text[k]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            k += 1
        yield etype, text[j:k - 1] if depth == 0 else text[j:k], text[i:k]
        i = k


def _bib_fields(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    pos = body.find(",")
    if pos < 0:
        return out
    s, n = body[pos + 1:], len(body[pos + 1:])
    i = 0
    while i < n:
        m = re.compile(r"\s*([A-Za-z][\w\-]*)\s*=\s*").match(s, i)
        if not m:
            i += 1
            continue
        key, i = m.group(1).lower(), m.end()
        if i >= n:
            break
        if s[i] == "{":
            depth, j = 1, i + 1
            while j < n and depth:
                depth += (s[j] == "{") - (s[j] == "}")
                j += 1
            val, i = s[i + 1:j - 1], j
        elif s[i] == '"':
            j = i + 1
            while j < n and not (s[j] == '"' and s[j - 1] != "\\"):
                j += 1
            val, i = s[i + 1:j], j + 1
        else:
            m2 = re.compile(r"[^,\s}]+").match(s, i)
            val, i = (m2.group(0) if m2 else ""), (m2.end() if m2 else i + 1)
        out[key] = re.sub(r"[{}]", "", val).strip()
    return out


def parse_bibtex(text: str, max_records: int) -> ParseResult:
    res = ParseResult("bibtex")
    for i, (etype, body, raw) in enumerate(_bib_entries(text)):
        if etype in ("comment", "string", "preamble"):
            continue
        if len(res.records) + len(res.errors) >= max_records:
            raise ParseError(f"تعداد رکورد از حد مجاز ({max_records}) بیشتر است")
        try:
            f = _bib_fields(body)
            rec = {"title": f.get("title", ""), "abstract": f.get("abstract", ""),
                   "authors": _split_authors(f.get("author", "")), "journal": f.get("journal") or f.get("booktitle", ""),
                   "publication_year": f.get("year", ""), "publication_date": f.get("year", ""), "doi": f.get("doi", ""),
                   "pmid": f.get("pmid", ""), "pmcid": f.get("pmcid", ""), "url": f.get("url", ""),
                   "keywords": f.get("keywords", ""), "publication_type": [etype], "language": f.get("language", ""),
                   "volume": f.get("volume", ""), "issue": f.get("number", ""), "pages": f.get("pages", ""),
                   "source_database": "bibtex", "raw_record": _raw(raw)}
            res.records.append(finalize_record(rec))
        except Exception:
            res.errors.append({"index": i, "message": "خطا در خواندن رکورد"})
    if not res.records and not res.errors:
        raise ParseError("رکورد BibTeX پیدا نشد")
    return res


# ───────────── JSON ─────────────
def _csl_authors(v) -> list[str]:
    out = []
    for a in v or []:
        if isinstance(a, dict):
            nm = ", ".join(x for x in (a.get("family"), a.get("given")) if x) or a.get("name") or a.get("literal") or ""
            if nm:
                out.append(nm)
        elif isinstance(a, str):
            out.append(a)
    return out


def parse_json(text: str, max_records: int) -> ParseResult:
    res = ParseResult("json")
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        # JSON Lines
        try:
            data = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
        except (json.JSONDecodeError, RecursionError):
            raise ParseError("JSON نامعتبر است")
    if isinstance(data, dict):
        for k in ("records", "items", "articles", "references", "data", "results"):
            if isinstance(data.get(k), list):
                data = data[k]
                break
        else:
            data = [data]
    if not isinstance(data, list):
        raise ParseError("ساختار JSON باید فهرست رکوردها باشد")
    for i, d in enumerate(data):
        if len(res.records) + len(res.errors) >= max_records:
            raise ParseError(f"تعداد رکورد از حد مجاز ({max_records}) بیشتر است")
        if not isinstance(d, dict):
            res.errors.append({"index": i, "message": "رکورد باید شیء JSON باشد"})
            continue
        try:
            low = {str(k).lower(): v for k, v in d.items()}
            flat = {k: (", ".join(map(str, v)) if isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v) else v)
                    for k, v in low.items()}
            mapping = _header_mapping([k for k, v in flat.items() if not isinstance(v, (dict, list))])
            rec = _map_row({k: v for k, v in flat.items() if not isinstance(v, (dict, list))}, mapping, raw=d)
            if isinstance(low.get("authors") or low.get("author"), list):
                av = low.get("authors") or low.get("author")
                rec["authors"] = _csl_authors(av)
            if isinstance(low.get("title"), list) and low["title"]:
                rec["title"] = str(low["title"][0])
            if isinstance(low.get("container-title"), (list, str)):
                ct = low["container-title"]
                rec["journal"] = ct[0] if isinstance(ct, list) and ct else ct if isinstance(ct, str) else ""
            iss = low.get("issued")
            if isinstance(iss, dict) and iss.get("date-parts"):
                rec["publication_year"] = str(iss["date-parts"][0][0])
            if isinstance(low.get("keywords"), list):
                rec["keywords"] = [str(x) for x in low["keywords"]]
            if isinstance(low.get("publication_type"), list):
                rec["publication_type"] = [str(x) for x in low["publication_type"]]
            if isinstance(low.get("affiliations"), list):
                rec["affiliations"] = [str(x) for x in low["affiliations"]]
            rec.setdefault("source_database", "json")
            res.records.append(finalize_record(rec))
        except Exception:
            res.errors.append({"index": i, "message": "خطا در خواندن رکورد"})
    return res


# ───────────── PubMed XML ─────────────
def _itext(e) -> str:
    return "".join(e.itertext()) if e is not None else ""


def parse_pubmed_xml(data: bytes, max_records: int) -> ParseResult:
    res = ParseResult("pubmed_xml")
    low = data[:200000].lower()
    if b"<!entity" in low or b"<!entity" in data.lower():
        raise ParseError("XML حاوی تعریف entity است و به دلایل امنیتی پذیرفته نمی‌شود")
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise ParseError("XML نامعتبر یا ناقص است")
    arts = root.findall(".//PubmedArticle") + root.findall(".//PubmedBookArticle")
    if not arts:
        raise ParseError("رکورد PubmedArticle در XML پیدا نشد")
    for i, a in enumerate(arts):
        if len(res.records) + len(res.errors) >= max_records:
            raise ParseError(f"تعداد رکورد از حد مجاز ({max_records}) بیشتر است")
        try:
            mc = a.find("MedlineCitation") if a.find("MedlineCitation") is not None else a.find("BookDocument")
            art = mc.find("Article") if mc is not None and mc.find("Article") is not None else (
                mc.find("ArticleTitle") if mc is not None else None)
            title = _itext(mc.find(".//ArticleTitle")) if mc is not None else ""
            # چکیده ساختاریافته: برچسب بخش‌ها حفظ می‌شود
            parts = []
            for ab in (mc.findall(".//Abstract/AbstractText") if mc is not None else []):
                lab = ab.get("Label")
                t = _itext(ab).strip()
                if t:
                    parts.append(f"{lab.upper()}: {t}" if lab else t)
            authors = []
            affs = []
            for au in (mc.findall(".//AuthorList/Author") if mc is not None else []):
                ln, fn = au.findtext("LastName") or "", au.findtext("ForeName") or au.findtext("Initials") or ""
                nm = ", ".join(x for x in (ln, fn) if x) or au.findtext("CollectiveName") or ""
                if nm:
                    authors.append(nm)
                for af in au.findall(".//Affiliation"):
                    if af.text:
                        affs.append(af.text)
            ids = {x.get("IdType"): (x.text or "") for x in a.findall(".//PubmedData/ArticleIdList/ArticleId")}
            doi = ids.get("doi") or next((x.text for x in a.findall(".//ELocationID") if x.get("EIdType") == "doi"), "")
            pd = a.find(".//Journal/JournalIssue/PubDate")
            year = (pd.findtext("Year") if pd is not None else "") or ""
            if not year and pd is not None:
                year = (pd.findtext("MedlineDate") or "")
            kws = [_itext(k) for k in a.findall(".//KeywordList/Keyword")] + \
                  [_itext(k) for k in a.findall(".//MeshHeadingList/MeshHeading/DescriptorName")]
            pmid = (mc.findtext("PMID") if mc is not None else "") or ids.get("pubmed", "")
            rec = {"title": title, "abstract": "\n".join(parts), "authors": authors,
                   "journal": a.findtext(".//Journal/Title") or a.findtext(".//Journal/ISOAbbreviation") or "",
                   "publication_year": year, "publication_date": year, "doi": doi, "pmid": pmid,
                   "pmcid": ids.get("pmc", ""), "keywords": kws,
                   "publication_type": [_itext(x) for x in a.findall(".//PublicationTypeList/PublicationType")],
                   "language": a.findtext(".//Language") or "", "volume": a.findtext(".//JournalIssue/Volume") or "",
                   "issue": a.findtext(".//JournalIssue/Issue") or "", "pages": a.findtext(".//Pagination/MedlinePgn") or "",
                   "affiliations": affs, "source_database": "pubmed",
                   "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
                   "raw_record": _raw(ET.tostring(a, encoding="unicode"))}
            res.records.append(finalize_record(rec))
        except Exception:
            res.errors.append({"index": i, "message": "خطا در خواندن رکورد"})
    return res


# ───────────── TXT ─────────────
def parse_txt(text: str, max_records: int) -> ParseResult:
    """TXT: اگر محتوا MEDLINE یا RIS باشد همان parser، وگرنه هر خط غیرخالی یک عنوان است."""
    if re.search(r"^TY  - ", text, re.M):
        r = parse_ris(text, max_records)
        r.format = "txt"
        return r
    if re.search(r"^PMID- ", text, re.M) or re.search(r"^TI  - ", text, re.M):
        r = parse_nbib(text, max_records)
        r.format = "txt"
        return r
    res = ParseResult("txt")
    res.warnings.append("txt_titles_only")
    for i, ln in enumerate(l.strip() for l in text.splitlines()):
        if not ln:
            continue
        if len(res.records) >= max_records:
            raise ParseError(f"تعداد رکورد از حد مجاز ({max_records}) بیشتر است")
        res.records.append(finalize_record({"title": ln, "source_database": "txt", "raw_record": _raw(ln)}))
    if not res.records:
        raise ParseError("رکوردی در فایل پیدا نشد")
    return res


def detect_format(filename: str, data: bytes) -> str:
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext not in SUPPORTED:
        raise ParseError("فرمت فایل پشتیبانی نمی‌شود (nbib, xml, ris, csv, bib, json, txt)")
    head = data[:2048].lstrip(b"\xef\xbb\xbf").lstrip()
    if ext == "xml" and not head.startswith((b"<", b"\xff\xfe", b"\xfe\xff")):
        raise ParseError("محتوای فایل XML معتبر نیست")
    if ext == "json" and not head.startswith((b"{", b"[")):
        raise ParseError("محتوای فایل JSON معتبر نیست")
    return SUPPORTED[ext]


def parse_bytes(filename: str, data: bytes, max_records: int = 10_000) -> ParseResult:
    fmt = detect_format(filename, data)
    if fmt == "pubmed_xml":
        res = parse_pubmed_xml(data, max_records)
        return res
    text, enc, warn = decode_bytes(data)
    fn = {"nbib": parse_nbib, "ris": parse_ris, "csv": parse_csv, "bibtex": parse_bibtex, "json": parse_json,
          "txt": parse_txt}[fmt]
    res = fn(text, max_records)
    res.encoding, res.warnings = enc, res.warnings + warn
    if not res.records and not res.errors:
        raise ParseError("رکوردی در فایل پیدا نشد")
    return res
