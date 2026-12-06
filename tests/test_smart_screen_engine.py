"""تست‌های موتور امتیازدهی، ModelManager و export؛ فریم‌ورک‌-آزاد.
توجه: encoder در این فایل یک MOCK قطعی است و فقط منطق ModelManager را تست می‌کند؛ تست مدل واقعی در
tests/test_smart_screen_real_model.py است و فقط در صورت نصب sentence-transformers و دسترسی به مدل اجرا می‌شود."""
import io
import time

import pytest

from app.modules.impl.smart_screen import embeddings as E
from app.modules.impl.smart_screen import exports as X
from app.modules.impl.smart_screen import scoring as S

PROTO = S.normalize_protocol({
    "research_question": "Does metformin improve glycemic control in adults with type 2 diabetes?",
    "population": "type 2 diabetes | T2DM; adults",
    "exposure_intervention": "metformin",
    "outcomes": "HbA1c | glycated hemoglobin; fasting glucose",
    "study_designs": ["randomized controlled trial", "cohort"],
    "inclusion_criteria": ["Adults with type 2 diabetes treated with metformin"],
    "exclusion_criteria": ["Animal studies", "Case reports"],
    "publication_year_range": {"from": 2000, "to": 2025},
    "language_criteria": ["eng"], "species": "human",
})

REL = {"title": "Metformin and HbA1c in adults with type 2 diabetes: a randomized controlled trial",
       "abstract": "BACKGROUND: Glycemic control is key. METHODS: We randomized 240 adults with type 2 diabetes to metformin or placebo. "
                   "RESULTS: HbA1c decreased and fasting glucose improved. CONCLUSIONS: Metformin improves glycemic control. "
                   "A limitation was short follow-up.",
       "keywords": ["Metformin", "Humans"], "publication_type": ["Randomized Controlled Trial"], "publication_year": 2020,
       "language": "eng", "authors": ["A, B"]}
IRR = {"title": "Soil microbial diversity in alpine meadows",
       "abstract": "We sampled soil cores from alpine meadows and sequenced bacterial communities across elevation gradients "
                   "to estimate diversity and community turnover over three seasons.",
       "keywords": ["Soil"], "publication_type": ["Journal Article"], "publication_year": 2019, "language": "eng", "authors": ["C, D"]}


def test_relevant_ranks_above_irrelevant_lexical_only():
    a = S.score_article(REL, PROTO, completeness_value=1.0)
    b = S.score_article(IRR, PROTO, completeness_value=1.0)
    assert a["relevance_score"] > b["relevance_score"] + 30
    assert a["category"] in ("A", "B") and a["decision"] == "include"
    assert b["category"] == "E" and b["decision"] == "exclude" and b["reason_code"]
    assert a["components"]["semantic"] is None and a["semantic_similarity_score"] is None   # بدون مدل: مؤلفهٔ معنایی ساخته نمی‌شود
    assert a["evidence"]["concepts"]["intervention"][0]["evidence_text"]                      # شاهد قابل ردیابی
    assert "semantic" not in a["weights_used"]


def test_semantic_component_used_when_provided():
    base = S.score_article(REL, PROTO, completeness_value=1.0)
    hi = S.score_article(REL, PROTO, semantic={"article_sim": 0.88, "range": [0.74, 0.88]}, completeness_value=1.0)
    lo = S.score_article(REL, PROTO, semantic={"article_sim": 0.70, "range": [0.74, 0.88]}, completeness_value=1.0)
    assert hi["relevance_score"] > base["relevance_score"] - 1 and hi["relevance_score"] > lo["relevance_score"]
    assert hi["semantic_similarity_score"] == 0.88 and hi["components"]["semantic"] == 1.0


def test_missing_data_is_not_scientific_zero():
    no_abs = {**REL, "abstract": "", "title": "Metformin in adults with type 2 diabetes"}
    r = S.score_article(no_abs, PROTO, completeness_value=0.5)
    assert "abstract" in r["missing_fields"] and "missing_abstract" in r["review_flags"]
    assert r["components"]["outcome"] is None          # نبود چکیده ≠ نبود پیامد
    assert r["relevance_score"] is not None and r["relevance_score"] > 30
    # عنوان بی‌ربط و بدون چکیده → D (اطلاعات ناکافی) نه E
    t = {"title": "Quarterly notes", "abstract": "", "keywords": [], "publication_type": [], "language": "eng", "publication_year": 2020}
    r2 = S.score_article(t, PROTO, completeness_value=0.15)
    assert r2["category"] == "D" and r2["decision"] == "uncertain"
    assert r2["reason_code"] == "no_abstract_or_insufficient_information"


def test_empty_record_insufficient_information():
    r = S.score_article({"title": "", "abstract": ""}, PROTO)
    assert r["relevance_score"] is None and r["category"] == "D" and "insufficient_information" in r["review_flags"]


def test_hard_exclusions_are_suggestions_with_codes():
    old = S.score_article({**REL, "publication_year": 1985}, PROTO, completeness_value=1.0)
    assert old["decision"] == "exclude" and old["reason_code"] == "outside_date_range" and old["category"] == "E"
    animal = {**REL, "title": "Metformin in diabetic mice", "abstract": "We treated diabetic mice with metformin in vivo and measured HbA1c.",
              "publication_type": ["Journal Article"], "keywords": ["Animals", "Metformin"]}
    r = S.score_article(animal, PROTO, completeness_value=1.0)
    assert r["reason_code"] == "animal_only" and r["decision"] == "exclude"
    cr = {**REL, "title": "A case report of metformin lactic acidosis", "publication_type": ["Case Reports"]}
    assert S.score_article(cr, PROTO, completeness_value=1.0)["reason_code"] == "wrong_publication_type"
    fr = S.score_article({**REL, "language": "fre"}, PROTO, completeness_value=1.0)
    assert fr["reason_code"] == "wrong_language"


def test_free_text_exclusion_match_goes_to_review_not_exclude():
    p = S.normalize_protocol({**PROTO, "exclusion_criteria": ["Pregnant women with gestational diabetes"]})
    a = {**REL, "abstract": REL["abstract"] + " Pregnant women with gestational diabetes were enrolled."}
    r = S.score_article(a, p, completeness_value=1.0)
    assert r["category"] == "D" and "ambiguous_exclusion" in r["review_flags"] and r["decision"] == "uncertain"


def test_confidence_is_estimate_and_independent():
    r = S.score_article(REL, PROTO, completeness_value=1.0)
    assert 0 <= r["confidence_score_estimate"] <= 1
    assert "confidence_score_estimate" in r and "probability" not in r
    # confidence از similarity به تنهایی ساخته نمی‌شود: مقدار عددی similarity تغییر بدهد، ترکیب سایر عوامل هم دخیل است
    low_meta = S.score_article(REL, PROTO, completeness_value=0.1)
    assert low_meta["confidence_score_estimate"] < r["confidence_score_estimate"]


def test_design_detection():
    assert S.detect_design(REL)["design"] == "randomized_controlled_trial"
    assert S.detect_design({"title": "x", "abstract": "A retrospective cohort study of 500 patients.", "publication_type": []})["design"] == "cohort"
    d = S.detect_design({"title": "Notes", "abstract": "", "publication_type": []})
    assert d["design"] == "unknown" and d["confidence"] == 0
    assert S.detect_design({"title": "T", "abstract": "", "publication_type": ["Meta-Analysis"]})["design"] == "meta_analysis"
    assert S.canonical_design("RCT") == "randomized_controlled_trial" and S.canonical_design("کوهورت") == "cohort"


def test_abstract_extraction_with_evidence_and_not_reported():
    info = S.extract_abstract_info(REL, PROTO)
    assert info["sample_size"]["value"] == 240 and "240" in info["sample_size"]["evidence_text"]
    assert info["study_design"]["value"] == "randomized_controlled_trial"
    assert info["limitations"]["status"] == "found" and info["intervention_exposure"]["status"] == "found"
    assert info["comparator"]["status"] == "not_reported"          # حدس زده نمی‌شود
    none = S.extract_abstract_info({"title": "T", "abstract": ""}, PROTO)
    assert none["population"]["status"] == "no_abstract"


def test_protocol_normalization_and_ready():
    p = S.normalize_protocol({"framework": "bogus", "species": "x", "inclusion_criteria": "a\nb", "publication_year_range": {"from": "abc", "to": 2020}})
    assert p["framework"] == "PICO" and p["species"] == "any" and p["inclusion_criteria"] == ["a", "b"]
    assert p["publication_year_range"] == {"from": None, "to": 2020}
    assert S.protocol_is_ready(S.normalize_protocol({}))
    assert not S.protocol_is_ready(PROTO)
    assert S.parse_concepts("diabetes|T2DM; adults, old people") == [["diabetes", "T2DM"], ["adults"], ["old people"]]


# ───────── ModelManager (MOCK encoder: فقط منطق مدیریت، نه کیفیت مدل) ─────────
class FakeEnc:
    dim, version = 16, "mock-1"

    def __init__(self, calls):
        self.calls = calls

    def encode(self, texts, kind, batch_size):
        self.calls.append((kind, list(texts)))
        out = []
        for t in texts:
            v = [0.0] * 16
            for w in t.lower().split():
                v[hash(w) % 16] += 1.0
            out.append(E.l2norm(v) if any(v) else [1.0] + [0.0] * 15)
        return out


def make_mgr(calls, **kw):
    loads = []

    def loader(backend, model_id, cache):
        loads.append(1)
        return FakeEnc(calls)
    m = E.ModelManager("e5_local", "mock/model", "/tmp/x", loader=loader, **kw)
    return m, loads


def test_model_manager_lazy_single_load_and_prefix_kinds():
    calls = []
    m, loads = make_mgr(calls)
    assert not m.loaded and not loads          # lazy: چیزی بارگذاری نشده
    m.embed_queries(["diabetes"])
    m.embed_passages(["title\nabstract"] * 3)
    m.embed_passages(["another"])
    assert len(loads) == 1 and m.loaded and m.info()["model_version"] == "mock-1"   # فقط یک‌بار load
    assert [c[0] for c in calls] == ["query", "passage", "passage"]


def test_model_manager_long_text_chunked_and_averaged():
    calls = []
    m, _ = make_mgr(calls)
    long = ". ".join(f"Sentence number {i} about metformin and diabetes" for i in range(200))
    v = m.embed_passages([long])[0]
    assert len(calls[-1][1]) == E.MAX_CHUNKS and abs(sum(x * x for x in v) - 1) < 1e-6


def test_model_unavailable_is_explicit_and_never_silent():
    def bad_loader(*a):
        raise E.ModelUnavailable("no model")
    m = E.ModelManager("e5_local", "x", "/tmp", loader=bad_loader)
    with pytest.raises(E.ModelUnavailable):
        m.embed_queries(["q"])
    assert m.last_error and not m.loaded
    with pytest.raises(E.ModelUnavailable):
        E.ModelManager("lexical_only", "", "").embed_queries(["q"])       # lexical_only هرگز embedding تولید نمی‌کند


def test_model_timeout():
    def slow(*a):
        time.sleep(1.5)
        return FakeEnc([])
    m = E.ModelManager("e5_local", "x", "/tmp", timeout=1, loader=slow)
    with pytest.raises(E.ModelTimeout):
        m.ensure_loaded()


def test_vector_roundtrip_and_cosine():
    v = E.l2norm([1, 2, 3])
    assert E.from_bytes(E.to_bytes(v)) == pytest.approx(v, abs=1e-6)
    assert E.cosine(v, v) == pytest.approx(1.0, abs=1e-6)
    assert E.content_hash("a", "m") != E.content_hash("a", "m2") and E.content_hash("a", "m", "query") != E.content_hash("a", "m")


# ───────── exports ─────────
ROWS = [{"id": 1, "title": "=HYPERLINK(\"http://x\")", "abstract": "Ab", "authors": ["Smith, J", "Doe, J"], "journal": "J",
         "publication_year": 2020, "doi": "10.1000/abc", "pmid": "00123", "keywords": ["a", "b"], "publication_type": ["RCT"],
         "category": "A", "final_decision": "include", "relevance_score": 81.5, "confidence_estimate_uncalibrated": 0.7,
         "source_files": ["x.nbib"]},
        {"id": 2, "title": "Persian: چکیده فارسی", "authors": [], "doi": None, "pmid": None}]


def test_csv_export_utf8_bom_text_ids_and_injection_guard():
    b = X.to_csv(ROWS)
    assert b.startswith(b"\xef\xbb\xbf")
    t = b.decode("utf-8-sig")
    assert "'=HYPERLINK" in t and "00123" in t and "چکیده فارسی" in t and "10.1000/abc" in t


def test_xlsx_export_roundtrip():
    from openpyxl import load_workbook
    p = X.build_prisma({"identified": 10, "parse_failed": 1, "duplicates_removed": 2, "screened_ta": 7, "excluded_ta": 3})
    wb = load_workbook(io.BytesIO(X.to_xlsx(ROWS, p)))
    ws = wb["articles"]
    hdr = [c.value for c in ws[1]]
    r = {h: c.value for h, c in zip(hdr, ws[2])}
    assert r["pmid"] == "00123" and r["doi"] == "10.1000/abc" and r["title"].startswith("'=")
    assert r["relevance_score"] == 81.5 and "prisma" in wb.sheetnames


def test_ris_and_nbib_roundtrip_through_parsers():
    from app.modules.impl.smart_screen import parsers as P
    rows = [{**ROWS[0], "title": "Metformin trial", "pmid": "00123", "pmcid": "PMC1234"}]
    r = P.parse_bytes("x.ris", X.to_ris(rows))
    assert r.records[0]["title"] == "Metformin trial" and r.records[0]["doi"] == "10.1000/abc" and r.records[0]["authors"] == ["Smith, J", "Doe, J"]
    n = P.parse_bytes("x.nbib", X.to_nbib(rows))
    assert n.records[0]["pmid"] == "00123" and n.records[0]["doi"] == "10.1000/abc" and n.records[0]["keywords"] == ["a", "b"]


def test_json_export():
    import json
    d = json.loads(X.to_json(ROWS, {"x": 1}))
    assert d["meta"] == {"x": 1} and len(d["records"]) == 2 and d["records"][1]["title"].startswith("Persian")


def test_prisma_counts_and_unknown_not_zero():
    p = X.build_prisma({"identified": 100, "parse_failed": 2, "duplicates_removed": 8, "merged_manually": 1, "screened_ta": 89,
                        "excluded_ta": 40, "excluded_ta_by_reason": {"wrong_population": 25, "wrong_outcome": 15}})
    assert p["records_after_duplicates_removed"] == 100 - 2 - 8 - 1 == 89
    assert p["reports_sought_for_retrieval"] is None and p["studies_included"] is None      # نه صفر و نه تخمین
    assert X.prisma_problems(p) == []
    bad = X.build_prisma({"identified": 10, "parse_failed": 0, "duplicates_removed": 0, "screened_ta": 12, "excluded_ta": 3,
                          "excluded_ta_by_reason": {"other": 1}})
    assert len(X.prisma_problems(bad)) == 2 + 0 or len(X.prisma_problems(bad)) >= 2
    assert ("Studies included", "not_recorded") in X.prisma_lines(p)
