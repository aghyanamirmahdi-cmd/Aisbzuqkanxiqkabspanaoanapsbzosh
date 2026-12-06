"""تست‌های API/DB/Worker ماژول SMART SCREEN (با conftest پروژه: FastAPI + SQLite in-memory).
encoder در این فایل MOCK است و فقط مسیر job/worker را تست می‌کند؛ تست مدل واقعی: test_smart_screen_real_model.py"""
import io
import pytest

from app.core import db as dbm
from app.modules.impl.smart_screen import embeddings as E
from app.modules.impl.smart_screen.config import load_config
from app.modules.impl.smart_screen.jobs import WorkerContext, process_one, recover_stale_jobs
from app.modules.impl.smart_screen.models import ScreeningArticle, ScreeningDecision, ScreeningJob

B = "/api/m/smart-screen"
NBIB1 = """PMID- 111
TI  - Metformin and HbA1c in adults with type 2 diabetes: a randomized controlled trial
AB  - We randomized 240 adults with type 2 diabetes to metformin or placebo. HbA1c decreased significantly with metformin treatment.
FAU - Smith, John
JT  - Diabetes J
DP  - 2020
LID - 10.1234/aaa [doi]
PT  - Randomized Controlled Trial
LA  - eng

PMID- 222
TI  - Soil microbial diversity in alpine meadows
AB  - We sampled soil cores from alpine meadows and sequenced bacterial communities across elevation gradients over three seasons.
FAU - Roe, Rick
JT  - Soil Biology
DP  - 2019
LA  - eng

PMID- 333
TI  - Short note without abstract
JT  - Misc
DP  - 2018
"""
CSV2 = ("Title,Abstract,Authors,Journal,Year,DOI,PMID\n"
        '"Metformin and HbA1c in adults with type 2 diabetes: a randomized controlled trial","","Smith, John",Diabetes J,2020,10.1234/aaa,111\n'
        '"Exercise and depression in adults","A cohort of 300 adults was followed for depression outcomes over two years.","Lee, K",Psych J,2021,10.1234/bbb,444\n')
PROTO = {"research_question": "Does metformin improve glycemic control in type 2 diabetes?", "population": "type 2 diabetes | T2DM",
         "exposure_intervention": "metformin", "outcomes": "HbA1c", "inclusion_criteria": ["Adults with type 2 diabetes"],
         "exclusion_criteria": ["Animal studies"], "study_designs": ["randomized controlled trial"]}


@pytest.fixture(autouse=True)
def _reset_models():
    E.ModelManager.reset_all()
    yield
    E.ModelManager.reset_all()


def ctx(mode="standalone", allow_models=True, loader=None):
    return WorkerContext(worker_id="t-worker", cfg=load_config(), mode=mode, allow_models=allow_models, model_loader=loader)


class _Enc:  # MOCK encoder
    dim, version = 8, "mock"

    def encode(self, texts, kind, batch_size):
        out = []
        for t in texts:
            v = [0.01] * 8
            for w in t.lower().split():
                v[hash(w) % 8] += 1
            n = sum(x * x for x in v) ** .5
            out.append([x / n for x in v])
        return out


def drain(c, n=10):
    for _ in range(n):
        if not process_one(c):
            return


def mk_project(c, title="P"):
    r = c.post(f"{B}/projects", json={"title": title})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def upload(c, pid, name, data):
    return c.post(f"{B}/projects/{pid}/imports", files={"file": (name, io.BytesIO(data if isinstance(data, bytes) else data.encode()), "text/plain")})


def ready_project(c, backend="lexical_only"):
    pid = mk_project(c)
    assert upload(c, pid, "a.nbib", NBIB1).status_code == 202
    drain(ctx(allow_models=False, mode="embedded"))
    assert c.put(f"{B}/projects/{pid}/protocol", json={"protocol": PROTO, "approve": True}).status_code == 200
    return pid


# ───────── دسترسی و مالکیت ─────────
def test_requires_login_and_module(new_client, owner):
    assert new_client().get(f"{B}/projects").status_code == 401
    mid = next(m["id"] for m in owner.get("/api/admin/modules").json() if m["key"] == "smart_screen")
    assert owner.patch(f"/api/admin/modules/{mid}", json={"is_active": False}).status_code == 200
    u = new_client(); u.register("x@example.com")
    assert u.get(f"{B}/projects").status_code in (403, 404)


def test_ownership_isolation(user_a, user_b):
    pid = ready_project(user_a)
    assert user_b.get(f"{B}/projects/{pid}").status_code == 404
    assert user_b.get(f"{B}/projects/{pid}/articles").status_code == 404
    assert user_b.delete(f"{B}/projects/{pid}").status_code == 404
    aid = user_a.get(f"{B}/projects/{pid}/articles").json()["items"][0]["id"]
    assert user_b.get(f"{B}/articles/{aid}").status_code == 404
    assert user_b.patch(f"{B}/articles/{aid}/decision", json={"decision": "include", "reason": "x"}).status_code == 404
    assert user_b.get(f"{B}/projects").json() == []


# ───────── پروتکل ─────────
def test_protocol_versioning_and_approval_required(user_a):
    pid = mk_project(user_a)
    assert upload(user_a, pid, "a.nbib", NBIB1).status_code == 202
    drain(ctx(allow_models=False, mode="embedded"))
    assert user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "lexical_only"}).status_code == 409   # پروتکل تأییدنشده
    v1 = user_a.put(f"{B}/projects/{pid}/protocol", json={"protocol": PROTO}).json()
    v1b = user_a.put(f"{B}/projects/{pid}/protocol", json={"protocol": PROTO}).json()
    assert v1["version"] == 1 and v1b["version"] == 1                     # بدون تغییر: نسخهٔ جدید ساخته نمی‌شود
    v2 = user_a.put(f"{B}/projects/{pid}/protocol", json={"protocol": {**PROTO, "outcomes": "HbA1c; fasting glucose"}, "approve": True}).json()
    assert v2["version"] == 2 and v2["approved_at"]
    assert user_a.put(f"{B}/projects/{pid}/protocol", json={"protocol": {}, "approve": True}).status_code == 422


# ───────── import ─────────
def test_import_via_worker_and_dedup_across_files(user_a):
    pid = mk_project(user_a)
    r = upload(user_a, pid, "a.nbib", NBIB1)
    assert r.status_code == 202 and r.json()["job"]["status"] == "queued"      # API فقط job می‌سازد
    assert user_a.get(f"{B}/projects/{pid}/articles").json()["total"] == 0     # تا وقتی worker نیامده چیزی پردازش نشده
    drain(ctx(allow_models=False, mode="embedded"))
    i = user_a.get(f"{B}/imports/{r.json()['import']['id']}").json()
    assert i["status"] == "completed" and i["imported_records"] == 3 and i["failed_records"] == 0 and i["job"]["progress_percent"] == 100
    assert upload(user_a, pid, "b.csv", CSV2).status_code == 202
    drain(ctx(allow_models=False, mode="embedded"))
    imps = user_a.get(f"{B}/projects/{pid}/imports").json()
    csv_imp = next(x for x in imps if x["filename"] == "b.csv")
    assert csv_imp["duplicate_records"] == 1 and csv_imp["imported_records"] == 1          # DOI یکسان → ادغام قطعی
    arts = user_a.get(f"{B}/projects/{pid}/articles?page_size=100").json()
    assert arts["total"] == 4
    merged = next(a for a in arts["items"] if a["doi"] == "10.1234/aaa")
    det = user_a.get(f"{B}/articles/{merged['id']}").json()
    assert {s["filename"] for s in det["sources"]} == {"a.nbib", "b.csv"} and det["pmid"] == "111"


def test_import_validation(user_a):
    pid = mk_project(user_a)
    assert upload(user_a, pid, "x.exe", b"abc").status_code == 422
    assert upload(user_a, pid, "x.nbib", b"   ").status_code == 422
    assert upload(user_a, pid, "../../x.nbib", NBIB1).status_code == 202               # نام فایل sanitize می‌شود
    bad = upload(user_a, pid, "bad.json", b"{not json")
    assert bad.status_code == 202
    drain(ctx(allow_models=False, mode="embedded"))
    st = user_a.get(f"{B}/imports/{bad.json()['import']['id']}").json()
    assert st["status"] == "failed" and st["error_summary"]
    big = upload(user_a, pid, "big.txt", b"x" * (load_config().max_file_mb * 1024 * 1024 + 10))
    assert big.status_code == 413


# ───────── غربالگری ─────────
def test_lexical_screening_end_to_end_and_confidence_label(user_a):
    pid = ready_project(user_a)
    r = user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "lexical_only"})
    assert r.status_code == 202
    jid = r.json()["job"]["id"]
    assert user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "lexical_only"}).status_code == 409   # job فعال
    drain(ctx(allow_models=False, mode="embedded"))
    j = user_a.get(f"{B}/jobs/{jid}").json()
    assert j["status"] == "completed" and j["progress_done"] == 3 and j["run_info"]["method"] == "lexical_only"
    items = user_a.get(f"{B}/projects/{pid}/articles?sort=relevance&order=desc").json()["items"]
    assert items[0]["pmid"] == "111" and items[0]["category"] in "AB" and items[0]["relevance_score"] > items[1]["relevance_score"]
    a = user_a.get(f"{B}/articles/{items[0]['id']}").json()
    d = next(x for x in a["decisions"] if x["is_current"])
    assert d["method"] == "lexical_only" and d["model_id"] == "" and d["semantic_similarity_score"] is None   # بدون مدل: مؤلفهٔ مدل‌محور جعل نمی‌شود
    assert d["algorithm_version"] and d["evidence"]["weights_used"] and "confidence_score_estimate" in d
    assert "confidence_estimate" in a and a["rationale"]
    st = user_a.get(f"{B}/projects/{pid}/statistics").json()
    assert "کالیبره نشده" in st["confidence_note"] and st["prisma"]["records_screened_title_abstract"] == 3
    assert st["prisma_problems"] == []
    # بدون چکیده: D (اطلاعات ناکافی)، نه حذف
    nab = next(i for i in items if i["pmid"] == "333")
    assert nab["category"] == "D" and nab["final_decision"] == "uncertain"


def test_rerun_creates_no_duplicate_decision_side_effects(user_a):
    pid = ready_project(user_a)
    for _ in range(2):
        user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "lexical_only"})
        drain(ctx(allow_models=False, mode="embedded"))
    db = dbm.SessionLocal()
    try:
        arts = db.query(ScreeningArticle).filter_by(project_id=pid).count()
        decs = db.query(ScreeningDecision).filter_by(project_id=pid).all()
        assert arts == 3 and len(decs) == 6 and sum(1 for d in decs if d.is_current) == 3
    finally:
        db.close()


def test_pause_resume_cancel_and_recovery(user_a):
    pid = ready_project(user_a)
    jid = user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "lexical_only"}).json()["job"]["id"]
    assert user_a.post(f"{B}/jobs/{jid}/pause").json()["status"] == "paused"
    assert process_one(ctx(allow_models=False, mode="embedded")) is False            # متوقف: برداشته نمی‌شود
    assert user_a.post(f"{B}/jobs/{jid}/resume").json()["status"] == "queued"
    # simulated restart: job در حال اجرا با heartbeat قدیمی → دوباره queued
    db = dbm.SessionLocal()
    try:
        from datetime import timedelta
        from app.core.db import utcnow
        j = db.get(ScreeningJob, jid)
        j.status, j.worker_id, j.heartbeat_at, j.attempts = "running", "dead", utcnow() - timedelta(hours=1), 1
        db.commit()
        assert recover_stale_jobs(db, load_config()) == 1
        assert db.get(ScreeningJob, jid).status == "queued"
    finally:
        db.close()
    assert user_a.post(f"{B}/jobs/{jid}/cancel").json()["status"] == "cancelled"
    assert user_a.post(f"{B}/jobs/{jid}/resume").status_code == 409


def test_model_unavailable_never_silent_fallback(user_a):
    pid = ready_project(user_a)
    def bad(*a):
        raise E.ModelUnavailable("offline")
    jid = user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "e5_local"}).json()["job"]["id"]
    drain(ctx(loader=bad))
    j = user_a.get(f"{B}/jobs/{jid}").json()
    assert j["status"] == "model_unavailable" and "مدل" in j["error_summary"]
    items = user_a.get(f"{B}/projects/{pid}/articles").json()["items"]
    assert all(i["relevance_score"] is None for i in items)                       # هیچ نتیجه‌ای جعل نشد
    # worker جاسازی‌شده هرگز jobهای مدل‌محور را برنمی‌دارد
    user_a.post(f"{B}/jobs/{jid}/resume")
    assert process_one(ctx(allow_models=False, mode="embedded")) is False


def test_explicit_fallback_is_labelled(user_a):
    pid = ready_project(user_a)
    assert user_a.patch(f"{B}/projects/{pid}", json={"settings": {"allow_fallback": True}}).status_code == 200
    def bad(*a):
        raise E.ModelUnavailable("offline")
    jid = user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "e5_local"}).json()["job"]["id"]
    drain(ctx(loader=bad))
    j = user_a.get(f"{B}/jobs/{jid}").json()
    assert j["status"] == "completed" and j["run_info"]["method"] == "lexical_fallback" and j["run_info"]["fallback_reason"]
    a = user_a.get(f"{B}/articles/{user_a.get(f'{B}/projects/{pid}/articles').json()['items'][0]['id']}").json()
    assert a["decisions"][0]["method"] == "lexical_fallback" and a["decisions"][0]["model_id"] == ""


def test_model_backend_job_with_mock_encoder_records_model_info(user_a):
    pid = ready_project(user_a)
    jid = user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "e5_local"}).json()["job"]["id"]
    drain(ctx(loader=lambda *a: _Enc()))
    j = user_a.get(f"{B}/jobs/{jid}").json()
    assert j["status"] == "completed" and j["run_info"]["model_id"] and j["run_info"]["model_version"] == "mock"
    a = user_a.get(f"{B}/articles/{user_a.get(f'{B}/projects/{pid}/articles').json()['items'][0]['id']}").json()
    d = a["decisions"][0]
    assert d["method"] == "e5_local" and d["semantic_similarity_score"] is not None and d["model_version"] == "mock"
    w = user_a.get(f"{B}/worker-status").json()
    assert w["any_online"] and w["workers"][0]["model_loaded"]


# ───────── تصمیم انسانی ─────────
def test_manual_override_audit_and_queue(user_a):
    pid = ready_project(user_a)
    user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "lexical_only"})
    drain(ctx(allow_models=False, mode="embedded"))
    q = user_a.get(f"{B}/projects/{pid}/review-queue").json()
    assert q["total"] >= 1                                                       # مورد بدون چکیده
    aid = next(i["id"] for i in q["items"] if i["pmid"] == "333")        # مقالهٔ بدون چکیده حتماً در صف است
    assert user_a.patch(f"{B}/articles/{aid}/decision", json={"decision": "exclude", "reason": ""}).status_code == 422   # دلیل الزامی
    r = user_a.patch(f"{B}/articles/{aid}/decision", json={"decision": "exclude", "reason": "off topic", "reason_code": "wrong_population", "notes": "n"})
    assert r.status_code == 200
    d = r.json()
    assert d["human_decision"] == "exclude" and d["final_decision"] == "exclude" and d["ai_decision"] == "uncertain"   # AI و انسان جدا
    assert d["review_actions"][0]["reason"] == "off topic" and d["review_actions"][0]["previous_decision"] == "uncertain"
    assert user_a.get(f"{B}/projects/{pid}/review-queue").json()["total"] == q["total"] - 1
    back = user_a.patch(f"{B}/articles/{aid}/decision", json={"decision": None, "reason": "undo"}).json()
    assert back["human_decision"] is None and back["final_decision"] == "uncertain"
    assert user_a.patch(f"{B}/articles/{aid}/decision", json={"decision": "bogus", "reason": "x"}).status_code == 422
    st = user_a.get(f"{B}/projects/{pid}/statistics").json()
    assert st["prisma_problems"] == []


# ───────── فیلتر، صفحه‌بندی، export ─────────
def test_pagination_filters_and_exports(user_a):
    pid = ready_project(user_a)
    upload(user_a, pid, "b.csv", CSV2); drain(ctx(allow_models=False, mode="embedded"))
    user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "lexical_only"}); drain(ctx(allow_models=False, mode="embedded"))
    p1 = user_a.get(f"{B}/projects/{pid}/articles?page_size=2&page=1").json()
    p2 = user_a.get(f"{B}/projects/{pid}/articles?page_size=2&page=2").json()
    assert p1["total"] == 4 and len(p1["items"]) == 2 and len(p2["items"]) == 2
    assert {i["id"] for i in p1["items"]}.isdisjoint({i["id"] for i in p2["items"]})
    assert user_a.get(f"{B}/projects/{pid}/articles?q=metformin").json()["total"] == 1
    assert user_a.get(f"{B}/projects/{pid}/articles?q=%25").json()["total"] == 0           # wildcard escape می‌شود
    assert user_a.get(f"{B}/projects/{pid}/articles?page_size=1000").status_code == 422
    assert user_a.get(f"{B}/projects/{pid}/articles?has_abstract=false").json()["total"] == 1
    for fmt in ("csv", "xlsx", "ris", "nbib", "json", "prisma"):
        r = user_a.post(f"{B}/projects/{pid}/exports", json={"format": fmt})
        assert r.status_code == 201, (fmt, r.text)
        dl = user_a.get(f"{B}/exports/{r.json()['id']}/download")
        assert dl.status_code == 200 and len(dl.content) > 20
        if fmt == "csv":
            t = dl.content.decode("utf-8-sig")
            assert "10.1234/aaa" in t and "relevance_score" in t and "confidence_estimate_uncalibrated" in t
    assert user_a.post(f"{B}/projects/{pid}/exports", json={"format": "exe"}).status_code == 422


def test_export_privacy(user_a, user_b):
    pid = ready_project(user_a)
    eid = user_a.post(f"{B}/projects/{pid}/exports", json={"format": "csv"}).json()["id"]
    assert user_b.get(f"{B}/exports/{eid}").status_code == 404
    assert user_b.get(f"{B}/exports/{eid}/download").status_code == 404
    assert user_b.delete(f"{B}/exports/{eid}").status_code == 404


# ───────── حذف و cascade ─────────
def test_delete_project_cascades(user_a):
    pid = ready_project(user_a)
    user_a.post(f"{B}/projects/{pid}/jobs/screen", json={"backend": "e5_local"}); drain(ctx(loader=lambda *a: _Enc()))
    user_a.post(f"{B}/projects/{pid}/exports", json={"format": "csv"})
    assert user_a.delete(f"{B}/projects/{pid}").status_code == 204
    db = dbm.SessionLocal()
    try:
        from app.modules.impl.smart_screen import models as M
        for T in (M.ScreeningArticle, M.ScreeningDecision, M.ScreeningEmbedding, M.ScreeningJob, M.ScreeningImport, M.ScreeningProtocol,
                  M.ScreeningFile, M.ScreeningExport, M.ScreeningReviewAction):
            assert db.query(T).filter_by(project_id=pid).count() == 0, T.__name__
        assert db.query(M.ScreeningAuditEvent).filter_by(kind="project_deleted").count() == 1
    finally:
        db.close()
    assert user_a.get(f"{B}/projects/{pid}").status_code == 404


def test_possible_duplicate_review_and_merge(user_a):
    pid = mk_project(user_a)
    t = "Randomized trial of metformin versus placebo in gestational diabetes mellitus"
    upload(user_a, pid, "a.csv", f"Title,Abstract,Year\n\"{t}\",,2019\n")
    upload(user_a, pid, "b.csv", f"Title,Abstract,Year\n\"{t.replace('Randomized', 'Randomised')}.\",,2019\n")
    drain(ctx(allow_models=False, mode="embedded"))
    d = user_a.get(f"{B}/projects/{pid}/duplicates").json()
    assert d["total"] == 1 and d["items"][0]["original"]
    dup = d["items"][0]
    assert user_a.post(f"{B}/articles/{dup['id']}/merge", json={"into": dup["duplicate_of_id"]}).status_code == 200
    assert user_a.get(f"{B}/projects/{pid}/articles").json()["total"] == 1
    st = user_a.get(f"{B}/projects/{pid}/statistics").json()
    assert st["prisma"]["records_merged_manually"] == 1 and st["prisma"]["records_after_duplicates_removed"] == 1


def test_settings_validation(user_a):
    pid = mk_project(user_a)
    assert user_a.patch(f"{B}/projects/{pid}", json={"settings": {"model_backend": "remote_worker"}}).status_code == 422
    assert user_a.patch(f"{B}/projects/{pid}", json={"settings": {"thresholds": {"A": 10, "B": 50}}}).status_code == 422
    assert user_a.patch(f"{B}/projects/{pid}", json={"settings": {"weights": {"semantic": 5}}}).status_code == 422
    ok = user_a.patch(f"{B}/projects/{pid}", json={"settings": {"thresholds": {"A": 80}, "batch_size": 8}})
    assert ok.status_code == 200 and ok.json()["settings"]["thresholds"]["A"] == 80


def test_existing_modules_still_registered(user_a):
    keys = {m["key"] for m in user_a.get("/api/modules").json()}
    assert {"mindtrack", "anki", "smart_screen", "study_space"} <= keys
    assert not ({"study", "tools"} & keys)
