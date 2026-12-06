"""موتور غربالگری (فریم‌ورک‌-آزاد): پروتکل، تطبیق مفاهیم، استخراج از چکیده، تشخیص نوع مطالعه،
امتیاز ارتباط، اطمینان تخمینی و تصمیم‌گیری.

اصول:
- relevance_score ≠ کیفیت علمی؛ confidence_score_estimate ≠ احتمال آماری (کالیبره نشده است).
- مقدار ناموجود صفر علمی نیست: مؤلفه‌ی غیرقابل‌ارزیابی None می‌شود و وزن‌ها renormalize می‌شوند.
- هیچ حذف غیرقابل‌بازگشتی وجود ندارد؛ فقط «پیشنهاد» تصمیم (include/exclude/maybe/uncertain) ثبت می‌شود."""
import math
import re
from statistics import pstdev

ALGORITHM_VERSION = "ss-score-1.0"

DEFAULT_WEIGHTS = {"semantic": 0.30, "title_keyword": 0.15, "population": 0.15, "intervention": 0.15,
                   "outcome": 0.15, "design": 0.10, "criteria": 0.0}
DEFAULT_THRESHOLDS = {"A": 70.0, "B": 55.0, "C": 40.0, "E": 25.0, "exclusion_match": 0.75,
                      "disagreement": 0.6, "low_confidence": 0.4}
# نگاشت cosine → ۰..۱؛ تجربی و کالیبره‌نشده (برای هر مدل/پروژه قابل تنظیم)
DEFAULT_SEMANTIC_RANGE = {"e5_local": [0.74, 0.88], "specter2_local": [0.55, 0.92]}

REASONS = ("wrong_population", "wrong_exposure_intervention", "wrong_outcome", "wrong_study_design",
           "wrong_publication_type", "outside_date_range", "animal_only", "no_abstract_or_insufficient_information",
           "duplicate", "wrong_language", "other")
FRAMEWORKS = ("PICO", "PECO", "PICOS", "SPIDER", "CUSTOM")

_STOP = set("""a an the of in on at for to with and or by from as is are was were be been this that these those
 it its into than then their there which who whom whose what when where how not no nor but if else any all
 can may might will would should could study studies patients patient using use used between among over under
 after before during per versus vs including include includes""".split()) | set("و در به از که این با برای را است یا".split())
_TOKEN = re.compile(r"[\w][\w\-']*", re.UNICODE)
_SENT = re.compile(r"(?<=[.!?؟])\s+|\n+")


# ───────────── پروتکل ─────────────
def _clip(s, n):
    return str(s or "").strip()[:n]


def _list(v, n=100, m=300):
    if isinstance(v, str):
        v = [x for x in re.split(r"\n", v)]
    return [_clip(x, m) for x in (v or []) if _clip(x, m)][:n]


def normalize_protocol(p: dict | None) -> dict:
    """پروتکل را اعتبارسنجی و به قالب استاندارد درمی‌آورد (فقط داده؛ هیچ کدی اجرا نمی‌شود)."""
    p = p or {}
    yr = p.get("publication_year_range") or {}
    out = {
        "project_title": _clip(p.get("project_title"), 300),
        "framework": (str(p.get("framework") or "PICO").upper() if str(p.get("framework") or "PICO").upper() in FRAMEWORKS else "PICO"),
        "research_question": _clip(p.get("research_question"), 2000),
        "research_objective": _clip(p.get("research_objective"), 2000),
        "population": _clip(p.get("population"), 2000),
        "exposure_intervention": _clip(p.get("exposure_intervention"), 2000),
        "comparator": _clip(p.get("comparator"), 2000),
        "outcomes": _clip(p.get("outcomes"), 2000),
        "study_designs": _list(p.get("study_designs"), 30, 100),
        "context": _clip(p.get("context"), 2000),
        "inclusion_criteria": _list(p.get("inclusion_criteria"), 50),
        "exclusion_criteria": _list(p.get("exclusion_criteria"), 50),
        "publication_year_range": {"from": _year(yr.get("from")), "to": _year(yr.get("to"))},
        "language_criteria": [x.lower() for x in _list(p.get("language_criteria"), 20, 20)],
        "species": p.get("species") if p.get("species") in ("any", "human", "animal") else "any",
        "full_text_required": bool(p.get("full_text_required", False)),
        "additional_notes": _clip(p.get("additional_notes"), 4000),
    }
    return out


def _year(v):
    try:
        y = int(v)
        return y if 1500 <= y <= 2200 else None
    except (TypeError, ValueError):
        return None


def protocol_is_ready(p: dict) -> list[str]:
    """خطاهای مانع اجرای غربالگری (پروتکل باید حداقل سؤال/موضوع یا معیار داشته باشد)."""
    errs = []
    if not (p.get("research_question") or p.get("research_objective") or p.get("population")
            or p.get("exposure_intervention") or p.get("inclusion_criteria")):
        errs.append("حداقل سؤال پژوهش، جمعیت/مداخله یا یک معیار ورود لازم است")
    return errs


# ───────────── متن و تطبیق ─────────────
def tokens(text: str) -> list[str]:
    return [t.casefold().strip("-'") for t in _TOKEN.findall(text or "")]


def stem(t: str) -> str:
    if not t.isascii() or len(t) < 5:
        return t
    if t.endswith("ies") and len(t) > 5:
        return t[:-3] + "y"
    for suf in ("ing", "ed", "es", "s"):
        if t.endswith(suf) and len(t) - len(suf) >= 4:
            return t[: -len(suf)]
    return t


def norm(text: str) -> str:
    """رشتهٔ مقایسه: توکن‌های stem‌شده با فاصلهٔ ابتدا/انتها برای تطبیق عبارت با مرز کلمه."""
    return " " + " ".join(stem(t) for t in tokens(text)) + " "


def parse_concepts(value) -> list[list[str]]:
    """متن آزاد → گروه‌های مفهومی؛ مترادف‌ها با | یا OR. جداکننده‌ی مفاهیم: خط جدید ; ؛ ,"""
    if not value:
        return []
    parts = value if isinstance(value, list) else re.split(r"[\n;؛,،]", str(value))
    groups = []
    for p in parts:
        syn = [s.strip() for s in re.split(r"\||\s+OR\s+", str(p)) if s.strip()]
        syn = [s for s in syn if len(tokens(s)) and not all(stem(t) in _STOP or t in _STOP for t in tokens(s))]
        if syn:
            groups.append(syn[:12])
    return groups[:40]


def content_terms(sentence: str) -> list[str]:
    seen, out = set(), []
    for t in tokens(sentence):
        s = stem(t)
        if len(t) > 2 and t not in _STOP and s not in seen:
            seen.add(s)
            out.append(s)
    return out


class Doc:
    """نمای قابل جست‌وجوی یک مقاله (عنوان/چکیده/کلیدواژه جدا برای ثبت منبع شاهد)."""

    def __init__(self, a: dict):
        self.title = a.get("title") or ""
        self.abstract = a.get("abstract") or ""
        self.keywords = a.get("keywords") or []
        self.pub_types = a.get("publication_type") or []
        self.n_title, self.n_abs = norm(self.title), norm(self.abstract)
        self.n_kw = norm(" ; ".join(self.keywords))
        self.sentences = [s.strip() for s in _SENT.split(self.abstract) if s.strip()]
        self.nsent = [norm(s) for s in self.sentences]
        self.all_terms = set((self.n_title + self.n_abs + self.n_kw).split())

    def has_abstract(self) -> bool:
        return len(self.abstract.strip()) >= 40


def _find(term: str, d: Doc):
    """(source, snippet) اولین محل تطبیق عبارت؛ وگرنه None."""
    nt = norm(term)
    if nt.strip() == "":
        return None
    if nt in d.n_title:
        return ("title", d.title[:300])
    if nt in d.n_kw:
        return ("keyword", next((k for k in d.keywords if nt in norm(k)), "")[:300])
    if nt in d.n_abs:
        for s, ns in zip(d.sentences, d.nsent):
            if nt in ns:
                return ("abstract", s[:300])
        return ("abstract", "")
    return None


def match_groups(groups: list[list[str]], d: Doc) -> list[dict]:
    res = []
    for g in groups:
        hit = None
        for term in g:
            r = _find(term, d)
            if r and (hit is None or (r[0] in ("title", "keyword") and hit["source"] == "abstract")):
                hit = {"concept": g[0], "matched_term": term, "source": r[0], "evidence_text": r[1]}
        res.append(hit or {"concept": g[0], "matched_term": None, "source": None, "evidence_text": ""})
    return res


def criterion_match(sentence: str, d: Doc) -> dict:
    """تطبیق واژگانی یک معیار آزاد: کسری از واژه‌های محتوایی که در متن مقاله هستند + جملهٔ شاهد."""
    terms = content_terms(sentence)
    if not terms:
        return {"fraction": None, "matched": [], "evidence_text": "", "source": None}
    hit = [t for t in terms if t in d.all_terms]
    best, src, bs = "", None, 0
    for s, ns in zip(d.sentences, d.nsent):
        c = sum(1 for t in terms if f" {t} " in ns)
        if c > bs:
            best, bs, src = s[:300], c, "abstract"
    if bs == 0 and hit:
        best, src = d.title[:300], "title" if any(f" {t} " in d.n_title for t in hit) else "keyword"
    return {"fraction": round(len(hit) / len(terms), 3), "matched": hit, "evidence_text": best, "source": src}


# ───────────── نوع مطالعه ─────────────
DESIGNS = ("systematic_review", "meta_analysis", "randomized_controlled_trial", "cohort", "case_control",
           "cross_sectional", "case_series", "case_report", "narrative_review", "animal_in_vitro", "qualitative")
DESIGN_LABEL = {"systematic_review": "مرور نظام‌مند", "meta_analysis": "متاآنالیز", "randomized_controlled_trial": "کارآزمایی تصادفی‌شده",
                "cohort": "کوهورت", "case_control": "مورد-شاهدی", "cross_sectional": "مقطعی", "case_series": "سری موارد",
                "case_report": "گزارش مورد", "narrative_review": "مرور روایتی", "animal_in_vitro": "حیوانی/آزمایشگاهی",
                "qualitative": "کیفی", "unknown": "نامشخص"}
_DESIGN_TEXT = {
    "meta_analysis": r"meta[- ]?analys[ie]s|metaanalys",
    "systematic_review": r"systematic(?:ally)? review|systematic literature review|scoping review",
    "randomized_controlled_trial": r"randomi[sz]ed|randomly (?:assigned|allocated)|\brct\b|double[- ]blind|placebo[- ]controlled",
    "cohort": r"\bcohort\b|prospective study|retrospective study|longitudinal study|follow[- ]up study",
    "case_control": r"case[- ]control",
    "cross_sectional": r"cross[- ]sectional|prevalence study|survey study",
    "case_series": r"case series",
    "case_report": r"case report|we (?:report|present|describe) a (?:\d+[- ]year[- ]old )?(?:case|patient)",
    "narrative_review": r"narrative review|literature review|\breview\b",
    "animal_in_vitro": r"\bin vitro\b|\bmice\b|\bmouse\b|\brats?\b|murine|cell lines?|rodent|\bin vivo\b|zebrafish",
    "qualitative": r"qualitative|thematic analysis|focus groups?|semi[- ]structured interview|grounded theory",
}
_PT_MAP = {"randomized controlled trial": "randomized_controlled_trial", "meta-analysis": "meta_analysis",
           "systematic review": "systematic_review", "case reports": "case_report", "review": "narrative_review",
           "clinical trial": "randomized_controlled_trial", "cohort studies": "cohort", "case-control studies": "case_control",
           "cross-sectional studies": "cross_sectional", "observational study": "cohort"}
_DESIGN_ALIAS = {"rct": "randomized_controlled_trial", "randomized": "randomized_controlled_trial", "randomised": "randomized_controlled_trial",
                 "trial": "randomized_controlled_trial", "كوهورت": "cohort", "کوهورت": "cohort", "کارآزمایی": "randomized_controlled_trial",
                 "مقطعی": "cross_sectional", "متاآنالیز": "meta_analysis", "مرور نظام‌مند": "systematic_review",
                 "مرور نظام مند": "systematic_review", "مورد-شاهدی": "case_control", "کیفی": "qualitative",
                 "animal": "animal_in_vitro", "in vitro": "animal_in_vitro", "case report": "case_report"}


def canonical_design(text: str) -> str | None:
    """رشتهٔ آزاد (از پروتکل) → نام استاندارد نوع مطالعه یا None."""
    t = (text or "").casefold().strip()
    for k, v in _DESIGN_ALIAS.items():
        if k in t:
            return v
    for d, rx in _DESIGN_TEXT.items():
        if d != "narrative_review" and re.search(rx, t):
            return d
    t2 = t.replace(" ", "_").replace("-", "_")
    return t2 if t2 in DESIGNS else None


def detect_design(a: dict) -> dict:
    """تشخیص نوع مطالعه فقط از اطلاعات قابل مشاهده (نوع انتشار/عنوان/چکیده/کلیدواژه). با evidence و confidence.
    فقط عنوان/چکیده در دسترس است؛ روش‌شناسی کامل فرض نمی‌شود (سقف اطمینان ۰٫۸۵)."""
    cands: dict[str, dict] = {}

    def add(design, conf, src, ev):
        if design not in cands or conf > cands[design]["confidence"]:
            cands[design] = {"design": design, "confidence": conf, "source": src, "evidence_text": ev[:300]}

    for pt in a.get("publication_type") or []:
        d = _PT_MAP.get(pt.casefold().strip())
        if d:
            add(d, 0.85 if d != "narrative_review" else 0.55, "publication_type", pt)
    title, abstract = a.get("title") or "", a.get("abstract") or ""
    kws = " ; ".join(a.get("keywords") or [])
    for d, rx in _DESIGN_TEXT.items():
        if d == "narrative_review":
            continue
        m = re.search(rx, title, re.I)
        if m:
            add(d, 0.8, "title", title)
        elif re.search(rx, kws, re.I):
            add(d, 0.6, "keyword", kws)
        else:
            for s in _SENT.split(abstract):
                m = re.search(rx, s, re.I)
                if m:
                    strong = re.search(r"\b(we|this|our|was|were)\b", s, re.I) is not None
                    # «in vitro/mice» در متن چکیده ضعیف‌تر از اعلام صریح طراحی است
                    add(d, 0.65 if strong else 0.45, "abstract", s)
                    break
    if "animal_in_vitro" in cands and "Humans" in (a.get("keywords") or []):
        cands["animal_in_vitro"]["confidence"] = min(cands["animal_in_vitro"]["confidence"], 0.3)
    if "Animals" in (a.get("keywords") or []) and "Humans" not in (a.get("keywords") or []):
        add("animal_in_vitro", 0.85, "keyword", "MeSH: Animals")
    if re.search(r"\breview\b", title, re.I) and not {"systematic_review", "meta_analysis"} & cands.keys():
        add("narrative_review", 0.6, "title", title)
    ranked = sorted(cands.values(), key=lambda x: -x["confidence"])
    if not ranked:
        return {"design": "unknown", "confidence": 0.0, "source": None, "evidence_text": "", "alternatives": []}
    top = dict(ranked[0])
    top["confidence"] = round(min(top["confidence"], 0.85), 2)
    top["alternatives"] = [{"design": r["design"], "confidence": round(r["confidence"], 2)} for r in ranked[1:4]]
    return top


# ───────────── استخراج از چکیده ─────────────
_SECTION = re.compile(r"(?:^|\n)\s*(BACKGROUND|INTRODUCTION|OBJECTIVES?|AIMS?|PURPOSE|METHODS?|DESIGN|SETTING|PARTICIPANTS|"
                      r"RESULTS?|FINDINGS|CONCLUSIONS?|LIMITATIONS?)\s*:\s*", re.I)
_N_PATTERNS = [
    re.compile(r"\b[nN]\s*=\s*(\d[\d,]*)"),
    re.compile(r"\b(\d[\d,]{1,8})\s+(?:\w+\s){0,2}?(patients|participants|adults|children|women|men|subjects|individuals|people|cases|students|"
               r"respondents|infants|veterans|volunteers|mothers|adolescents)\b", re.I),
    re.compile(r"\b(?:total of|enrolled|recruited|randomi[sz]ed)\s+(\d[\d,]*)\b", re.I),
]


def split_abstract_sections(abstract: str) -> dict[str, str]:
    parts = _SECTION.split(abstract or "")
    out: dict[str, str] = {}
    for i in range(1, len(parts) - 1, 2):
        out[parts[i].upper().rstrip("S")] = parts[i + 1].strip()
    return out


def extract_abstract_info(a: dict, protocol: dict, d: Doc | None = None) -> dict:
    """هر مقدار با evidence_text؛ در صورت نبود: status=not_reported (حدس زده نمی‌شود)."""
    d = d or Doc(a)
    NR = {"value": None, "evidence_text": "", "source": None, "status": "not_reported"}
    if not d.has_abstract():
        return {k: dict(NR, status="no_abstract") for k in
                ("objective", "study_design", "population", "sample_size", "intervention_exposure", "comparator", "outcomes",
                 "main_finding", "limitations")}
    secs = split_abstract_sections(d.abstract)
    out: dict[str, dict] = {}

    def sec(*names):
        for n in names:
            if secs.get(n):
                return secs[n]
        return ""

    obj = sec("OBJECTIVE", "AIM", "PURPOSE", "BACKGROUND", "INTRODUCTION")
    if not obj and d.sentences:
        m = next((s for s in d.sentences if re.search(r"\b(aim|objective|purpose|we (?:aimed|sought|evaluated|investigated|examined|assessed))\b", s, re.I)), "")
        obj = m
    out["objective"] = {"value": obj[:400], "evidence_text": obj[:400], "source": "abstract", "status": "found"} if obj else dict(NR)
    des = detect_design(a)
    out["study_design"] = ({"value": des["design"], "evidence_text": des["evidence_text"], "source": des["source"], "status": "found",
                            "confidence": des["confidence"]} if des["design"] != "unknown" else dict(NR))
    ss = None
    for rx in _N_PATTERNS:
        m = rx.search(d.abstract)
        if m:
            s0 = max(0, m.start() - 60)
            ss = {"value": int(m.group(1).replace(",", "")), "evidence_text": d.abstract[s0:m.end() + 60].replace("\n", " "),
                  "source": "abstract", "status": "found"}
            break
    out["sample_size"] = ss or dict(NR)
    for key, field in (("population", "population"), ("intervention_exposure", "exposure_intervention"),
                       ("comparator", "comparator"), ("outcomes", "outcomes")):
        ms = []
        for g in parse_concepts(protocol.get(field)):       # شاهد فقط از جملات چکیده (نه عنوان)
            for s, ns in zip(d.sentences, d.nsent):
                t = next((t for t in g if norm(t) in ns), None)
                if t:
                    ms.append({"concept": g[0], "evidence_text": s[:300]})
                    break
        out[key] = ({"value": [m["concept"] for m in ms], "evidence_text": ms[0]["evidence_text"], "source": "abstract",
                     "status": "found"} if ms else dict(NR))
    res = sec("CONCLUSION", "RESULT", "FINDING")
    if not res and d.sentences:
        res = d.sentences[-1]
    out["main_finding"] = {"value": res[:400], "evidence_text": res[:400], "source": "abstract", "status": "found"} if res else dict(NR)
    lim = sec("LIMITATION") or next((s for s in d.sentences if re.search(r"\blimitation", s, re.I)), "")
    out["limitations"] = {"value": lim[:300], "evidence_text": lim[:300], "source": "abstract", "status": "found"} if lim else dict(NR)
    return out


# ───────────── امتیازدهی ─────────────
def semantic_to_unit(sim: float | None, rng) -> float | None:
    if sim is None:
        return None
    lo, hi = rng
    return max(0.0, min(1.0, (sim - lo) / (hi - lo))) if hi > lo else None


def _combine(comps: dict, weights: dict, keys=None) -> tuple[float | None, list[str]]:
    num = den = 0.0
    missing = []
    for k, w in weights.items():
        if keys is not None and k not in keys:
            continue
        if w <= 0:
            continue
        v = comps.get(k)
        if v is None:
            missing.append(k)
            continue
        num += w * v
        den += w
    return (100.0 * num / den if den > 0 else None), missing


def score_article(a: dict, protocol: dict, *, semantic: dict | None = None, weights: dict | None = None,
                  thresholds: dict | None = None, completeness_value: float = 0.0) -> dict:
    """
    a: رکورد مقاله؛ protocol: پروتکل نرمال‌شده؛
    semantic: {"article_sim": cosine|None, "criteria": {"inclusion":[cos|None], "exclusion":[cos|None]}, "range":[lo,hi]} یا None
    (None = backend بدون مدل: lexical_only؛ هیچ مؤلفه‌ی معنایی ساخته نمی‌شود)
    """
    W = {**DEFAULT_WEIGHTS, **(weights or {})}
    T = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    d = Doc(a)
    ev: dict = {"concepts": {}, "criteria": {"inclusion": [], "exclusion": []}, "structured": []}
    comp: dict[str, float | None] = {}
    flags: list[str] = []

    # --- مؤلفه‌های مفهومی PICO ---
    groups_by_field = {"population": parse_concepts(protocol.get("population")),
                       "intervention": parse_concepts(protocol.get("exposure_intervention")),
                       "outcome": parse_concepts(protocol.get("outcomes"))}
    abstract_ok = d.has_abstract()
    all_groups: list[list[str]] = []
    for name, groups in groups_by_field.items():
        all_groups += groups
        if not groups:
            comp[name] = None
            continue
        ms = match_groups(groups, d)
        ev["concepts"][name] = ms
        frac = sum(1 for m in ms if m["source"]) / len(ms)
        any_title = any(m["source"] in ("title", "keyword") for m in ms)
        # بدون چکیده و بدون هیچ شاهدی در عنوان، «نبود شاهد» ≠ «نبود ویژگی» → مؤلفه ناموجود
        comp[name] = None if (not abstract_ok and not any_title) else round(frac, 3)
    # --- عنوان/کلیدواژه ---
    rq_groups = [[t] for t in content_terms(protocol.get("research_question") or protocol.get("research_objective") or "")][:12]
    tk_groups = all_groups + (rq_groups if not all_groups else [])
    if tk_groups:
        ms = match_groups(tk_groups, d)
        tk = sum(1.0 for m in ms if m["source"] in ("title", "keyword")) / len(ms)
        comp["title_keyword"] = round(tk, 3) if (d.title or d.keywords) else None
        ev["concepts"]["title_keyword"] = [m for m in ms if m["source"] in ("title", "keyword")]
    else:
        comp["title_keyword"] = None
    # --- نوع مطالعه ---
    design = detect_design(a)
    ev["design"] = design
    wanted = {canonical_design(x) for x in protocol.get("study_designs") or []} - {None}
    if not wanted:
        comp["design"] = None
    elif design["design"] == "unknown":
        comp["design"] = None
    else:
        comp["design"] = 1.0 if design["design"] in wanted else (0.0 if design["confidence"] >= 0.6 else None)
    # --- معیارهای ورود/خروج (آزاد) ---
    sem = semantic or {}
    rng = sem.get("range") or [0.74, 0.88]
    sem_inc = (sem.get("criteria") or {}).get("inclusion") or []
    sem_exc = (sem.get("criteria") or {}).get("exclusion") or []
    inc_signals = []
    for i, c in enumerate(protocol.get("inclusion_criteria") or []):
        m = criterion_match(c, d)
        s_cos = sem_inc[i] if i < len(sem_inc) else None
        s_unit = semantic_to_unit(s_cos, rng)
        vals = [v for v in (m["fraction"], s_unit) if v is not None]
        sig = round(sum(vals) / len(vals), 3) if vals else None
        ev["criteria"]["inclusion"].append({"criterion": c, "lexical_fraction": m["fraction"], "semantic_similarity": s_cos,
                                            "signal": sig, "evidence_text": m["evidence_text"], "source": m["source"]})
        if sig is not None:
            inc_signals.append(sig)
    comp["criteria"] = round(sum(inc_signals) / len(inc_signals), 3) if inc_signals else None
    exc_flag = []
    for i, c in enumerate(protocol.get("exclusion_criteria") or []):
        m = criterion_match(c, d)
        s_cos = sem_exc[i] if i < len(sem_exc) else None
        s_unit = semantic_to_unit(s_cos, rng)
        ev["criteria"]["exclusion"].append({"criterion": c, "lexical_fraction": m["fraction"], "semantic_similarity": s_cos,
                                            "signal": s_unit, "evidence_text": m["evidence_text"], "source": m["source"]})
        if m["fraction"] is not None and m["fraction"] >= T["exclusion_match"] and len(m["matched"]) >= 2:
            exc_flag.append(c)
    # --- semantic ---
    art_sim = sem.get("article_sim")
    comp["semantic"] = semantic_to_unit(art_sim, rng)

    total, missing = _combine(comp, W)
    lex, _ = _combine(comp, W, keys={k for k in W if k != "semantic"})
    relevance = round(total, 1) if total is not None else None

    # --- قواعد ساختاری exclude (شواهد قطعی از metadata) ---
    hard = None
    yr = a.get("publication_year")
    rg = protocol.get("publication_year_range") or {}
    if yr and ((rg.get("from") and yr < rg["from"]) or (rg.get("to") and yr > rg["to"])):
        hard = ("outside_date_range", f"سال انتشار {yr} خارج از بازهٔ پروتکل است", "metadata", str(yr))
    langs = protocol.get("language_criteria") or []
    lang = (a.get("language") or "").lower()
    if not hard and langs and lang and not any(lang.startswith(x[:2]) or x.startswith(lang[:2]) for x in langs):
        hard = ("wrong_language", f"زبان مقاله ({lang}) با معیار زبان پروتکل نمی‌خواند", "metadata", lang)
    if not hard and protocol.get("species") == "human" and design["design"] == "animal_in_vitro" and design["confidence"] >= 0.7:
        hard = ("animal_only", "شواهد مطالعهٔ حیوانی/آزمایشگاهی در حالی که پروتکل فقط انسانی است", design["source"], design["evidence_text"])
    if not hard:
        for c in protocol.get("exclusion_criteria") or []:
            cd = canonical_design(c)
            if cd and cd == design["design"] and design["confidence"] >= 0.7 and cd != "narrative_review":
                code = "wrong_publication_type" if cd in ("case_report", "systematic_review", "meta_analysis") else "wrong_study_design"
                hard = (code, f"نوع مطالعه با معیار خروج مطابقت دارد: «{c}»", design["source"], design["evidence_text"])
                break
    if hard:
        ev["structured"].append({"reason_code": hard[0], "message": hard[1], "source": hard[2], "evidence_text": hard[3], "direct": True})

    # --- اطمینان تخمینی ---
    vals = [v for k, v in comp.items() if v is not None and W.get(k, 0) > 0]
    n_possible = sum(1 for k, w in W.items() if w > 0)
    comp_cov = len(vals) / n_possible if n_possible else 0
    agree = 1 - min(1.0, (max(vals) - min(vals)) * 0.8) if len(vals) >= 2 else (0.5 if vals else 0.0)
    dist = 0.0
    if relevance is not None:
        dist = min(1.0, min(abs(relevance - T[k]) for k in ("A", "B", "C", "E")) / 15.0)
    conf = round(max(0.0, min(1.0, 0.30 * comp_cov + 0.25 * agree + 0.25 * dist + 0.20 * completeness_value)), 3)

    # --- تصمیم ---
    sem_v, lex_unit = comp.get("semantic"), (lex / 100.0 if lex is not None else None)
    if sem_v is not None and lex_unit is not None and abs(sem_v - lex_unit) >= T["disagreement"]:
        flags.append("signal_disagreement")
    if not abstract_ok:
        flags.append("missing_abstract")
    if completeness_value < 0.5:
        flags.append("incomplete_metadata")
    if exc_flag:
        flags.append("ambiguous_exclusion")
    category, decision, reason = "D", "uncertain", None
    if hard:
        category, decision, reason = "E", "exclude", hard[0]
        rationale = hard[1] + " (قاعدهٔ ساختاری؛ پیشنهاد است و رکورد حذف نمی‌شود)"
    elif relevance is None or len(vals) == 0:
        reason = "no_abstract_or_insufficient_information"
        rationale = "اطلاعات کافی برای ارزیابی ارتباط در دسترس نیست؛ نیازمند بررسی انسانی"
        flags.append("insufficient_information")
    else:
        if relevance >= T["A"]:
            category, decision = "A", "include"
        elif relevance >= T["B"]:
            category, decision = "B", "include"
        elif relevance >= T["C"]:
            category, decision = "C", "maybe"
        elif relevance >= T["E"]:
            category, decision = "D", "uncertain"
        else:
            category, decision = "E", "exclude"
        if category == "E" and (not abstract_ok):
            category, decision, reason = "D", "uncertain", "no_abstract_or_insufficient_information"
            flags.append("insufficient_information")
        elif category == "E":
            reason = _weakest_reason(comp)
        if exc_flag and category in ("A", "B", "C"):
            category, decision = "D", "uncertain"
        if "signal_disagreement" in flags and category in ("A", "E"):
            category, decision = "D", "uncertain"
        if conf < T["low_confidence"] and category == "E":
            category, decision, reason = "D", "uncertain", None
            flags.append("low_confidence")
        if conf < T["low_confidence"] and "low_confidence" not in flags:
            flags.append("low_confidence")
        rationale = _rationale(relevance, comp, ev, category, exc_flag, reason, W, missing)
    if category == "D" and "insufficient_information" not in flags and not hard and "ambiguous_exclusion" not in flags \
            and "signal_disagreement" not in flags and "low_confidence" not in flags:
        flags.append("borderline")
    inc_crit = comp.get("criteria")
    return {
        "relevance_score": relevance,
        "semantic_similarity_score": (round(art_sim, 4) if art_sim is not None else None),
        "lexical_score": round(lex, 1) if lex is not None else None,
        "criteria_match_score": round(inc_crit * 100, 1) if inc_crit is not None else None,
        "confidence_score_estimate": conf,
        "category": category, "decision": decision, "reason_code": reason, "rationale": rationale,
        "components": comp, "evidence": ev, "missing_fields": sorted(set(missing) | ({"abstract"} if not abstract_ok else set())),
        "review_flags": sorted(set(flags)), "exclusion_flagged_criteria": exc_flag,
        "weights_used": {k: v for k, v in W.items() if v > 0 and k not in missing},
        "algorithm_version": ALGORITHM_VERSION,
    }


def _weakest_reason(comp: dict) -> str | None:
    m = {"population": "wrong_population", "intervention": "wrong_exposure_intervention", "outcome": "wrong_outcome",
         "design": "wrong_study_design"}
    c = [(v, k) for k, v in comp.items() if k in m and v is not None]
    return m[min(c)[1]] if c and min(c)[0] < 0.5 else "other"


_LBL = {"semantic": "شباهت معنایی", "title_keyword": "عنوان/کلیدواژه", "population": "جمعیت", "intervention": "مداخله/مواجهه",
        "outcome": "پیامد", "design": "نوع مطالعه", "criteria": "معیارهای ورود"}


def _rationale(rel, comp, ev, cat, exc, reason, W, missing) -> str:
    parts = [f"امتیاز ارتباط {rel:.0f} از ۱۰۰"]
    have = [f"{_LBL[k]} {v * 100:.0f}٪" for k, v in comp.items() if v is not None and W.get(k, 0) > 0]
    if have:
        parts.append("مؤلفه‌ها: " + "، ".join(have))
    if missing:
        parts.append("غیرقابل‌ارزیابی (نادیده، نه صفر): " + "، ".join(_LBL.get(k, k) for k in missing))
    if exc:
        parts.append("تطبیق احتمالی با معیار خروج: " + "؛ ".join(exc[:2]) + " (نیازمند بررسی انسانی)")
    if cat == "E" and reason:
        parts.append(f"دلیل پیشنهادی: {reason}")
    return ". ".join(parts) + "."


def category_to_decision(c: str) -> str:
    return {"A": "include", "B": "include", "C": "maybe", "D": "uncertain", "E": "exclude"}[c]
