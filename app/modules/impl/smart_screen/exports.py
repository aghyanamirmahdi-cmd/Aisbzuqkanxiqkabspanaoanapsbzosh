"""خروجی‌ها: CSV (UTF-8 با BOM برای Excel)، XLSX، RIS، NBIB، JSON و گزارش PRISMA. فریم‌ورک‌-آزاد.
- DOI/PMID به‌صورت متن ذخیره می‌شوند (صفرهای ابتدایی حفظ می‌شود).
- جلوگیری از CSV/Formula injection: سلول‌های متنی که با = + - @ شروع شوند با ' پیشوند می‌گیرند."""
import csv
import io
import json

COLUMNS = ["id", "title", "abstract", "authors", "journal", "publication_year", "doi", "pmid", "pmcid", "url", "keywords",
           "publication_type", "language", "category", "final_decision", "ai_decision", "human_decision",
           "relevance_score", "confidence_estimate_uncalibrated", "semantic_similarity_score", "lexical_score",
           "criteria_match_score", "reason_code", "rationale", "review_flags", "missing_fields", "duplicate_status",
           "model_id", "model_version", "algorithm_version", "protocol_version", "source_files"]
_DANGER = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = "; ".join(str(x) for x in v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return v
    s = str(v)
    return "'" + s if s.startswith(_DANGER) else s


def row_for_export(a: dict) -> dict:
    return {c: a.get(c) for c in COLUMNS}


def to_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(COLUMNS)
    for r in rows:
        w.writerow([safe_cell(r.get(c)) for c in COLUMNS])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")      # BOM: Excel فارسی را درست نشان می‌دهد


def to_xlsx(rows: list[dict], prisma: dict | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell.cell import Cell  # noqa: F401
    wb = Workbook()
    ws = wb.active
    ws.title = "articles"
    ws.append(COLUMNS)
    text_cols = {COLUMNS.index(c) for c in ("doi", "pmid", "pmcid")}
    for r in rows:
        vals = [safe_cell(r.get(c)) for c in COLUMNS]
        ws.append(vals)
        for i in text_cols:
            cell = ws.cell(row=ws.max_row, column=i + 1)
            cell.value = str(vals[i]) if vals[i] != "" else None
            cell.data_type = "s"
            cell.number_format = "@"
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.data_type = "s"
    ws.freeze_panes = "B2"
    if prisma:
        ps = wb.create_sheet("prisma")
        ps.append(["item", "value"])
        for k, v in prisma_lines(prisma):
            ps.append([safe_cell(k), safe_cell(v)])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_json(rows: list[dict], meta: dict | None = None) -> bytes:
    return json.dumps({"meta": meta or {}, "records": [row_for_export(r) for r in rows]}, ensure_ascii=False, indent=1).encode("utf-8")


def _ris_val(s) -> str:
    return " ".join(str(s or "").split())


def to_ris(rows: list[dict]) -> bytes:
    out = []
    for r in rows:
        out.append("TY  - JOUR")
        for k, t in (("title", "TI"),):
            if r.get(k):
                out.append(f"{t}  - {_ris_val(r[k])}")
        for au in r.get("authors") or []:
            out.append(f"AU  - {_ris_val(au)}")
        if r.get("abstract"):
            out.append(f"AB  - {_ris_val(r['abstract'])}")
        if r.get("journal"):
            out.append(f"JO  - {_ris_val(r['journal'])}")
        if r.get("publication_year"):
            out.append(f"PY  - {r['publication_year']}")
        for k, t in (("doi", "DO"), ("url", "UR"), ("volume", "VL"), ("issue", "IS"), ("pages", "SP"), ("language", "LA")):
            if r.get(k):
                out.append(f"{t}  - {_ris_val(r[k])}")
        for kw in r.get("keywords") or []:
            out.append(f"KW  - {_ris_val(kw)}")
        if r.get("pmid"):
            out.append(f"AN  - {r['pmid']}")
            out.append("DB  - PubMed")
        if r.get("pmcid"):
            out.append(f"C2  - {r['pmcid']}")
        note = f"SMART SCREEN category={r.get('category') or ''}; decision={r.get('final_decision') or ''}; relevance={r.get('relevance_score') if r.get('relevance_score') is not None else ''}"
        out.append(f"N1  - {note}")
        out.append("ER  - ")
        out.append("")
    return "\r\n".join(out).encode("utf-8")


def _wrap_medline(tag: str, text: str) -> list[str]:
    text = _ris_val(text)
    lines, first = [], True
    while text:
        width = 74
        chunk = text[:width]
        if len(text) > width:
            cut = chunk.rfind(" ")
            if cut > 20:
                chunk = text[:cut]
        lines.append((f"{tag:<4}- " if first else "      ") + chunk.strip())
        text = text[len(chunk):].lstrip()
        first = False
    return lines


def to_nbib(rows: list[dict]) -> bytes:
    """MEDLINE/NBIB سادهٔ سازگار با مدیران منابع (فقط فیلدهای موجود)."""
    out = []
    for r in rows:
        if r.get("pmid"):
            out.append(f"PMID- {r['pmid']}")
        if r.get("title"):
            out += _wrap_medline("TI", r["title"])
        if r.get("abstract"):
            out += _wrap_medline("AB", r["abstract"])
        for au in r.get("authors") or []:
            out += _wrap_medline("FAU", au)
        if r.get("journal"):
            out += _wrap_medline("JT", r["journal"])
        if r.get("publication_year"):
            out.append(f"DP  - {r['publication_year']}")
        if r.get("doi"):
            out.append(f"LID - {r['doi']} [doi]")
        for kw in r.get("keywords") or []:
            out += _wrap_medline("OT", kw)
        for pt in r.get("publication_type") or []:
            out += _wrap_medline("PT", pt)
        for k, t in (("language", "LA"), ("volume", "VI"), ("issue", "IP"), ("pages", "PG")):
            if r.get(k):
                out.append(f"{t:<4}- {_ris_val(r[k])}")
        out.append("")
    return "\n".join(out).encode("utf-8")


# ───────────── PRISMA ─────────────
def build_prisma(c: dict) -> dict:
    """c: شمارش‌های خام (None = ثبت نشده). هیچ عددی ساخته/تخمین زده نمی‌شود.
    ورودی‌ها: identified, parse_failed, duplicates_removed, possible_duplicates_open, merged_manually, screened_ta,
    excluded_ta, excluded_ta_by_reason, reports_sought, fulltext_assessed, fulltext_excluded_by_reason, included, uncertain_ta"""
    g = c.get
    ident, failed, dups = g("identified"), g("parse_failed"), g("duplicates_removed")
    merged = g("merged_manually") or 0
    imported = (ident - failed - dups) if None not in (ident, failed, dups) else None
    after_dup = (imported - merged) if imported is not None else None
    return {
        "records_identified": ident,
        "records_not_parsed": failed,
        "duplicate_records_removed": dups,
        "records_merged_manually": merged,
        "records_after_duplicates_removed": after_dup,
        "possible_duplicates_pending_review": g("possible_duplicates_open"),
        "records_screened_title_abstract": g("screened_ta"),
        "records_excluded_title_abstract": g("excluded_ta"),
        "excluded_title_abstract_by_reason": g("excluded_ta_by_reason") or {},
        "records_uncertain_pending_human_review": g("uncertain_ta"),
        "reports_sought_for_retrieval": g("reports_sought"),
        "fulltext_reports_assessed": g("fulltext_assessed"),
        "fulltext_exclusions_by_reason": g("fulltext_excluded_by_reason"),
        "studies_included": g("included"),
        "notes": ["not_recorded = ثبت نشده (صفر یا تخمین نیست)",
                  "این گزارش فقط شمارش‌های ثبت‌شده در SMART SCREEN است و به‌معنای انطباق کامل مرور با PRISMA 2020 نیست."],
    }


def prisma_problems(p: dict) -> list[str]:
    """بررسی سازگاری شمارش‌ها؛ فهرست ناسازگاری‌ها (خالی = سازگار)."""
    errs = []
    s, e, a = p["records_screened_title_abstract"], p["records_excluded_title_abstract"], p["records_after_duplicates_removed"]
    if None not in (s, a) and s > a:
        errs.append("تعداد غربال‌شده از تعداد پس از حذف تکراری بیشتر است")
    if None not in (s, e) and e > s:
        errs.append("تعداد حذف‌شده در عنوان/چکیده از تعداد غربال‌شده بیشتر است")
    r = p["excluded_title_abstract_by_reason"]
    if e is not None and r and sum(r.values()) != e:
        errs.append("مجموع دلایل حذف با تعداد حذف‌شده برابر نیست")
    return errs


def prisma_lines(p: dict) -> list[tuple[str, object]]:
    def v(x):
        return "not_recorded" if x is None else x
    L = [("Records identified", v(p["records_identified"])), ("Records not parsed (failed rows)", v(p["records_not_parsed"])),
         ("Duplicate records removed (automatic)", v(p["duplicate_records_removed"])),
         ("Records merged manually", v(p["records_merged_manually"])),
         ("Records after duplicates removed", v(p["records_after_duplicates_removed"])),
         ("Possible duplicates pending review", v(p["possible_duplicates_pending_review"])),
         ("Records screened (title/abstract)", v(p["records_screened_title_abstract"])),
         ("Records excluded (title/abstract)", v(p["records_excluded_title_abstract"])),
         ("Uncertain - pending human review", v(p["records_uncertain_pending_human_review"])),
         ("Reports sought for retrieval", v(p["reports_sought_for_retrieval"])),
         ("Full-text reports assessed", v(p["fulltext_reports_assessed"])),
         ("Studies included", v(p["studies_included"]))]
    for k, n in (p.get("excluded_title_abstract_by_reason") or {}).items():
        L.append((f"Excluded (title/abstract): {k}", n))
    for k, n in (p.get("fulltext_exclusions_by_reason") or {}).items():
        L.append((f"Excluded (full text): {k}", n))
    L += [("Note", n) for n in p["notes"]]
    return L
