"""صف پردازش پایدار (در DB)، اجرای job ورود فایل و job غربالگری، heartbeat و بازیابی.
- claim اتمی با UPDATE ... WHERE status='queued' (CAS؛ روی PostgreSQL و SQLite یکسان کار می‌کند).
- هر batch در یک تراکنش: نتایج + cursor + progress با هم commit می‌شوند → idempotent و قابل ادامه پس از restart.
- اگر وضعیت job توسط کاربر عوض شود (pause/cancel)، CAS شکست می‌خورد، batch rollback می‌شود و worker بدون خطا می‌ایستد."""
import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, or_, select, update

from app.core import db as dbm
from app.core.db import utcnow
from app.files.storage import get_storage

from . import embeddings as E
from . import parsers as P
from . import scoring as S
from .config import MODEL_BACKENDS, SSConfig
from .dedup import DedupIndex, merge_missing
from .models import (ScreeningArticle, ScreeningDecision, ScreeningEmbedding, ScreeningFile, ScreeningImport, ScreeningJob,
                     ScreeningProject, ScreeningProtocol, ScreeningWorker)
from .normalize import completeness
from .service import REVIEW_FLAGS, audit_event

log = logging.getLogger("smart_screen.jobs")
MAX_ATTEMPTS = 5
IMPORT_BATCH = 200


@dataclass
class WorkerContext:
    worker_id: str
    cfg: SSConfig
    mode: str = "standalone"            # standalone | embedded
    allow_models: bool = True           # embedded (داخل وب) هرگز مدل بارگذاری نمی‌کند
    hostname: str = ""
    model_loader: object = None         # فقط برای تست واحد (تزریق encoder mock)
    state: dict = field(default_factory=dict)

    def can_run(self, backend: str | None) -> bool:
        return backend == "lexical_only" or (self.allow_models and backend in MODEL_BACKENDS)


# ───────────── worker registry / queue ─────────────
def touch_worker(db, ctx: WorkerContext, **kw) -> None:
    w = db.get(ScreeningWorker, ctx.worker_id)
    if not w:
        w = ScreeningWorker(worker_id=ctx.worker_id, mode=ctx.mode, hostname=ctx.hostname[:120])
        db.add(w)
    w.last_heartbeat = utcnow()
    w.mode = ctx.mode
    for k, v in kw.items():
        setattr(w, k, v)
    db.commit()


def recover_stale_jobs(db, cfg: SSConfig) -> int:
    """jobهای running با heartbeat قدیمی (worker مرده/restart) → queued تا از cursor ادامه یابند."""
    cutoff = utcnow() - timedelta(seconds=cfg.stale_job_seconds)
    n = 0
    for j in db.scalars(select(ScreeningJob).where(ScreeningJob.status == "running",
                                                    or_(ScreeningJob.heartbeat_at < cutoff, ScreeningJob.heartbeat_at.is_(None)))).all():
        new, stage = ("failed", "stale") if j.attempts >= MAX_ATTEMPTS else ("queued", "recovered_after_restart")
        r = db.execute(update(ScreeningJob).where(ScreeningJob.id == j.id, ScreeningJob.status == "running",
                                                  ScreeningJob.heartbeat_at == j.heartbeat_at)
                       .values(status=new, current_stage=stage, worker_id="",
                               error_summary="worker پاسخ نداد؛ job از آخرین نقطهٔ امن ادامه می‌یابد" if new == "queued"
                               else "تعداد تلاش‌های مجاز تمام شد"))
        n += r.rowcount or 0
    db.commit()
    return n


def claim_next_job(db, ctx: WorkerContext) -> int | None:
    running = db.scalar(select(func.count(ScreeningJob.id)).where(ScreeningJob.status == "running")) or 0
    if running >= ctx.cfg.max_concurrent_jobs:
        return None
    busy = set(db.scalars(select(ScreeningJob.project_id).where(ScreeningJob.status == "running")).all())
    for j in db.scalars(select(ScreeningJob).where(ScreeningJob.status == "queued").order_by(ScreeningJob.id).limit(25)).all():
        if j.project_id in busy:
            continue
        if j.job_type == "screen" and not ctx.can_run((j.params or {}).get("backend")):
            continue
        now = utcnow()
        r = db.execute(update(ScreeningJob).where(ScreeningJob.id == j.id, ScreeningJob.status == "queued").values(
            status="running", worker_id=ctx.worker_id, started_at=func.coalesce(ScreeningJob.started_at, now),
            heartbeat_at=now, attempts=ScreeningJob.attempts + 1, current_stage="starting"))
        db.commit()
        if r.rowcount == 1:
            return j.id
    return None


def _cas(db, job_id: int, worker_id: str, **values) -> bool:
    r = db.execute(update(ScreeningJob).where(ScreeningJob.id == job_id, ScreeningJob.status == "running",
                                              ScreeningJob.worker_id == worker_id).values(heartbeat_at=utcnow(), **values))
    return r.rowcount == 1


def _heartbeat(job_id: int, worker_id: str, stage: str | None = None) -> None:
    db = dbm.SessionLocal()
    try:
        vals = {"current_stage": stage} if stage else {}
        _cas(db, job_id, worker_id, **vals)
        db.commit()
    finally:
        db.close()


def _finish(db, job_id: int, worker_id: str, status: str, error: str = "", stage: str | None = None, **values) -> None:
    now = utcnow()
    db.execute(update(ScreeningJob).where(ScreeningJob.id == job_id, ScreeningJob.status == "running",
                                          ScreeningJob.worker_id == worker_id).values(
        status=status, error_summary=error[:1000], current_stage=stage or status, heartbeat_at=now,
        completed_at=now if status in ("completed", "failed") else None, **values))
    db.commit()


def process_one(ctx: WorkerContext) -> bool:
    """یک job را claim و اجرا می‌کند؛ True اگر کاری انجام شد."""
    db = dbm.SessionLocal()
    try:
        touch_worker(db, ctx)
        recover_stale_jobs(db, ctx.cfg)
        jid = claim_next_job(db, ctx)
    finally:
        db.close()
    if jid is None:
        return False
    try:
        db = dbm.SessionLocal()
        try:
            job = db.get(ScreeningJob, jid)
            jtype = job.job_type
        finally:
            db.close()
        if jtype == "import":
            run_import_job(jid, ctx)
        else:
            run_screen_job(jid, ctx)
    except Exception as e:  # خطای پیش‌بینی‌نشده: job failed می‌شود، worker زنده می‌ماند؛ متن کامل/ورودی لاگ نمی‌شود
        log.exception("job %s crashed", jid)
        db = dbm.SessionLocal()
        try:
            _finish(db, jid, ctx.worker_id, "failed", f"خطای داخلی worker ({type(e).__name__})")
            touch_worker(db, ctx, last_error=f"{type(e).__name__}")
        finally:
            db.close()
    db = dbm.SessionLocal()
    try:
        touch_worker(db, ctx, last_job_at=utcnow(), jobs_done=(db.get(ScreeningWorker, ctx.worker_id).jobs_done or 0) + 1)
    finally:
        db.close()
    return True


# ───────────── import job ─────────────
def _article_fields(rec: dict) -> dict:
    raw = rec.get("raw_record")
    return dict(doi=rec["doi"], pmid=rec["pmid"], pmcid=rec["pmcid"], title=rec["title"], abstract=rec["abstract"],
                authors=rec["authors"], journal=rec["journal"], publication_year=rec["publication_year"],
                publication_date=rec["publication_date"], url=rec["url"], keywords=rec["keywords"],
                publication_type=rec["publication_type"], language=rec["language"], volume=rec["volume"], issue=rec["issue"],
                pages=rec["pages"], affiliations=rec["affiliations"], source_database=rec["source_database"],
                raw_record=({"text": raw} if isinstance(raw, str) else raw), warnings=rec["warnings"],
                metadata_completeness=completeness(rec), has_abstract=len(rec["abstract"].strip()) >= 40)


def _build_index(db, project_id: int, th: float) -> DedupIndex:
    ix = DedupIndex(th)
    q = select(ScreeningArticle.id, ScreeningArticle.doi, ScreeningArticle.pmid, ScreeningArticle.pmcid, ScreeningArticle.title,
               ScreeningArticle.publication_year, ScreeningArticle.authors).where(
        ScreeningArticle.project_id == project_id, ScreeningArticle.dup_status != "merged")
    for r in db.execute(q):
        ix.add(r[0], {"doi": r[1], "pmid": r[2], "pmcid": r[3], "title": r[4], "publication_year": r[5], "authors": r[6] or []})
    return ix


def _import_record(db, ix: DedupIndex, imp, project_id: int, idx: int, rec: dict) -> str:
    """یک رکورد را وارد می‌کند: new | dup (ادغام قطعی) | possible (رکورد جدید با پرچم احتمالی)."""
    m = ix.find(rec)
    src = {"import_id": imp.id, "filename": imp.filename, "record_index": idx, "doi": rec["doi"], "pmid": rec["pmid"],
           "pmcid": rec["pmcid"]}
    if m and m.certain:
        ex = db.get(ScreeningArticle, m.article_id)
        cur = {k: getattr(ex, k) for k in ("title", "abstract", "journal", "doi", "pmid", "pmcid", "url", "language", "volume", "issue",
                                           "pages", "publication_year", "publication_date", "authors", "keywords",
                                           "publication_type", "affiliations")}
        for k in ("doi", "pmid", "pmcid"):     # شناسه‌ای که متعلق به رکورد دیگری است پر نمی‌شود (UNIQUE)
            v = rec.get(k)
            if v and getattr(ix, k).get(v, ex.id) != ex.id:
                rec = {**rec, k: None}
        changed = merge_missing(cur, rec)
        for k in changed:
            setattr(ex, k, cur[k])
        ex.has_abstract = len((ex.abstract or "").strip()) >= 40
        ex.sources = list(ex.sources or []) + [{**src, "duplicate_kind": m.kind, "filled_fields": changed}]
        db.flush()
        ix.add(ex.id, cur)
        return "dup"
    a = ScreeningArticle(project_id=project_id, import_id=imp.id, record_index=idx, sources=[src], **_article_fields(rec))
    if m:
        a.dup_status, a.duplicate_of_id, a.dup_similarity = "possible", m.article_id, m.similarity
    db.add(a)
    db.flush()
    ix.add(a.id, rec)
    return "possible" if m else "new"


def run_import_job(job_id: int, ctx: WorkerContext) -> None:
    cfg, wid = ctx.cfg, ctx.worker_id
    db = dbm.SessionLocal()
    try:
        job = db.get(ScreeningJob, job_id)
        imp = db.get(ScreeningImport, job.import_id)
        project = db.get(ScreeningProject, job.project_id)
        f = db.get(ScreeningFile, imp.file_id) if imp.file_id else None
        if not f or f.status != "stored":
            imp.status = "failed"
            imp.error_summary = [{"index": -1, "message": "فایل ورودی دیگر در دسترس نیست"}]
            db.commit()
            _finish(db, job_id, wid, "failed", "فایل ورودی در دسترس نیست")
            return
        try:
            data = get_storage().get(f.storage_key)
            res = P.parse_bytes(imp.filename, data, cfg.max_import_records)
        except (P.ParseError, FileNotFoundError) as e:
            imp.status = "failed"
            imp.error_summary = [{"index": -1, "message": str(e) if isinstance(e, P.ParseError) else "فایل در دسترس نیست"}]
            audit_event(db, project.id, job.user_id, "import_failed", {"import_id": imp.id})
            db.commit()
            _finish(db, job_id, wid, "failed", imp.error_summary[0]["message"])
            return
        existing = db.scalar(select(func.count(ScreeningArticle.id)).where(ScreeningArticle.project_id == project.id)) or 0
        if imp.processed_records == 0 and existing + len(res.records) > cfg.max_import_records:
            imp.status = "failed"
            imp.error_summary = [{"index": -1, "message": f"سقف {cfg.max_import_records} رکورد برای هر پروژه رعایت نشده است"}]
            db.commit()
            _finish(db, job_id, wid, "failed", imp.error_summary[0]["message"])
            return
        total = len(res.records)
        imp.status, imp.format, imp.encoding = "processing", res.format, res.encoding
        imp.total_records = total + len(res.errors)
        imp.failed_records = len(res.errors)          # مقدار مطلق: با resume دوباره شمرده نمی‌شود
        imp.error_summary = res.errors[:200]
        imp.warnings = res.warnings[:50]
        imp.preview = [{"title": r["title"][:200], "authors": r["authors"][:3], "year": r["publication_year"], "doi": r["doi"],
                        "pmid": r["pmid"], "has_abstract": bool(r["abstract"])} for r in res.records[:5]]
        if not _cas(db, job_id, wid, progress_total=total, current_stage="importing"):
            db.rollback()
            return
        db.commit()
        st = (project.settings or {}).get("dup_fuzzy_threshold", 0.92)
        ix = _build_index(db, project.id, st)
        pos = imp.processed_records
        while pos < total:
            chunk = res.records[pos:pos + IMPORT_BATCH]
            n_new = n_dup = n_poss = n_fail = 0
            for off, rec in enumerate(chunk):
                idx = pos + off
                try:
                    with db.begin_nested():        # savepoint: خطای یک رکورد فقط همان رکورد را برمی‌گرداند
                        kind = _import_record(db, ix, imp, project.id, idx, rec)
                    n_new += kind == "new"
                    n_dup += kind == "dup"
                    n_poss += kind == "possible"
                except Exception:
                    n_fail += 1
                    log.exception("import record failed")
            pos += len(chunk)
            imp.processed_records = pos
            imp.imported_records = (imp.imported_records or 0) + n_new
            imp.duplicate_records = (imp.duplicate_records or 0) + n_dup
            imp.possible_duplicate_records = (imp.possible_duplicate_records or 0) + n_poss
            imp.failed_records = (imp.failed_records or 0) + n_fail
            ok = _cas(db, job_id, wid, progress_done=pos, progress_percent=100.0 * pos / max(total, 1), current_stage="importing")
            if not ok:       # pause/cancel/از دست رفتن مالکیت: batch برگردانده می‌شود، هیچ side effect تکراری نمی‌ماند
                db.rollback()
                return
            db.commit()
        imp.status, imp.completed_at = "completed", utcnow()
        audit_event(db, project.id, job.user_id, "import_completed",
                    {"import_id": imp.id, "imported": imp.imported_records, "duplicates": imp.duplicate_records,
                     "possible_duplicates": imp.possible_duplicate_records, "failed": imp.failed_records})
        if imp.duplicate_records or imp.possible_duplicate_records:
            audit_event(db, project.id, job.user_id, "deduplication", {"import_id": imp.id, "certain": imp.duplicate_records,
                                                                      "possible": imp.possible_duplicate_records})
        # فایل خام پس از پردازش پاک می‌شود (رکورد خام در raw_record نگه‌داری شده است)
        try:
            get_storage().delete(f.storage_key)
            f.status, f.size = "deleted_after_processing", 0
        except Exception:
            pass
        db.commit()
        _finish(db, job_id, wid, "completed", stage="completed", progress_done=total, progress_percent=100.0, progress_total=total)
    finally:
        db.close()


# ───────────── screen job ─────────────
def query_text(p: dict) -> str:
    L = [p.get("research_question"), p.get("research_objective")]
    for lab, k in (("Population", "population"), ("Intervention or exposure", "exposure_intervention"),
                   ("Comparator", "comparator"), ("Outcomes", "outcomes"), ("Context", "context")):
        if p.get(k):
            L.append(f"{lab}: {p[k]}")
    if p.get("study_designs"):
        L.append("Study design: " + ", ".join(p["study_designs"]))
    return "\n".join(x for x in L if x)


def _vec_cache_get(db, project_id: int, model_id: str, keys: list[str]) -> dict[str, list[float]]:
    out = {}
    for i in range(0, len(keys), 400):
        for r in db.scalars(select(ScreeningEmbedding).where(ScreeningEmbedding.project_id == project_id,
                                                             ScreeningEmbedding.model_id == model_id,
                                                             ScreeningEmbedding.cache_key.in_(keys[i:i + 400]))):
            out[r.cache_key] = E.from_bytes(r.vector_data)
    return out


def _vec_cache_put(db, project_id, article_id, scope, model_id, version, key, chash, vec) -> None:
    db.add(ScreeningEmbedding(project_id=project_id, article_id=article_id, scope=scope, model_id=model_id, model_version=version or "",
                              cache_key=key, content_hash=chash, dim=len(vec), vector_data=E.to_bytes(vec)))


def _get_manager(ctx: WorkerContext, backend: str, model_id: str):
    c = ctx.cfg
    return E.ModelManager.get(backend, model_id, c.model_cache_dir, c.model_timeout_seconds, c.batch_size,
                              loader=ctx.model_loader, load_timeout=c.model_load_timeout_seconds)


def _load_with_heartbeat(mm, job_id: int, wid: str) -> None:
    """بارگذاری/دانلود مدل ممکن است دقایقی طول بکشد؛ در این مدت heartbeat job قطع نشود."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(mm.ensure_loaded)
        while True:
            try:
                fut.result(timeout=10)
                return
            except FutTimeout:
                _heartbeat(job_id, wid, "loading_model")


def run_screen_job(job_id: int, ctx: WorkerContext) -> None:
    cfg, wid = ctx.cfg, ctx.worker_id
    db = dbm.SessionLocal()
    try:
        job = db.get(ScreeningJob, job_id)
        pr_row = db.scalar(select(ScreeningProtocol).where(ScreeningProtocol.project_id == job.project_id,
                                                           ScreeningProtocol.version == job.params["protocol_version"]))
        if not pr_row:
            _finish(db, job_id, wid, "failed", "نسخهٔ پروتکل یافت نشد")
            return
        proto = S.normalize_protocol(pr_row.protocol_json)
        prm = job.params
        backend, model_id = prm["backend"], prm.get("embedding_model") or ""
        method, mm, mver, fb_reason = backend, None, "", None
        if backend in MODEL_BACKENDS:
            try:
                mm = _get_manager(ctx, backend, model_id)
                _load_with_heartbeat(mm, job_id, wid)
                mver = mm.info()["model_version"] or ""
                touch_worker(db, ctx, backend=backend, model_id=model_id, model_version=mver, model_loaded=True, last_error="")
            except (E.ModelUnavailable, E.ModelTimeout) as e:
                touch_worker(db, ctx, backend=backend, model_id=model_id, model_loaded=False, last_error=str(e)[:500])
                if prm.get("allow_fallback"):    # فقط با انتخاب آگاهانه؛ با برچسب صریح ثبت می‌شود
                    method, mm, fb_reason = "lexical_fallback", None, str(e)[:300]
                else:
                    _finish(db, job_id, wid, "model_unavailable", f"مدل در دسترس نیست: {e}", stage="model_unavailable")
                    audit_event(db, job.project_id, job.user_id, "model_unavailable", {"job_id": job_id, "backend": backend})
                    db.commit()
                    return
        else:
            touch_worker(db, ctx, backend="lexical_only")
        run_info = {"method": method, "backend_requested": backend, "model_id": model_id if mm else "",
                    "model_version": mver, "fallback_reason": fb_reason, "algorithm_version": S.ALGORITHM_VERSION,
                    "weights": prm["weights"], "thresholds": prm["thresholds"], "semantic_range": prm["semantic_range"],
                    "inference": mm.info()["inference"] if mm else "none", "started_by_worker": wid,
                    "uncalibrated_notice": "امتیاز شباهت/اطمینان تخمینی کالیبره نشده است"}
        inc, exc = proto["inclusion_criteria"], proto["exclusion_criteria"]
        qv = cvecs = None
        if mm:
            texts = [query_text(proto)] + inc + exc
            keys = [f"q:{E.content_hash(t, model_id, 'query')[:40]}" for t in texts]
            cached = _vec_cache_get(db, job.project_id, model_id, keys)
            miss = [i for i, k in enumerate(keys) if k not in cached]
            if miss:
                try:
                    new = mm.embed_queries([texts[i] for i in miss])
                except (E.ModelUnavailable, E.ModelTimeout) as e:
                    _finish(db, job_id, wid, "model_unavailable", f"inference ناموفق: {e}", stage="model_unavailable")
                    return
                for i, v in zip(miss, new):
                    cached[keys[i]] = v
                    _vec_cache_put(db, job.project_id, None, "query", model_id, mver, keys[i], keys[i][2:], v)
                db.commit()
            qv = cached[keys[0]]
            cvecs = [cached[k] for k in keys[1:]]
        db.execute(update(ScreeningJob).where(ScreeningJob.id == job_id).values(run_info=run_info))
        db.commit()
        total = db.scalar(select(func.count(ScreeningArticle.id)).where(
            ScreeningArticle.project_id == job.project_id, ScreeningArticle.dup_status != "merged")) or 0
        if not _cas(db, job_id, wid, progress_total=total, current_stage="screening"):
            db.rollback()
            return
        db.commit()
        done, failed, inf_ms_total = job.progress_done, job.progress_failed, 0.0
        cursor = job.cursor_id
        bs = max(1, int(prm.get("batch_size") or cfg.batch_size))
        while True:
            batch = db.scalars(select(ScreeningArticle).where(
                ScreeningArticle.project_id == job.project_id, ScreeningArticle.dup_status != "merged",
                ScreeningArticle.id > cursor).order_by(ScreeningArticle.id).limit(bs)).all()
            if not batch:
                break
            adicts = [{"title": a.title, "abstract": a.abstract, "keywords": a.keywords or [],
                       "publication_type": a.publication_type or [], "publication_year": a.publication_year,
                       "language": a.language, "authors": a.authors or []} for a in batch]
            avecs: list = [None] * len(batch)
            t0 = time.monotonic()
            if mm:
                texts = [E.article_text(d) for d in adicts]
                hashes = [E.content_hash(t, model_id) for t in texts]
                keys = [f"a:{a.id}:{h[:40]}" for a, h in zip(batch, hashes)]
                cached = _vec_cache_get(db, job.project_id, model_id, keys)
                miss = [i for i, k in enumerate(keys) if k not in cached and texts[i].strip()]
                if miss:
                    try:
                        new = mm.embed_passages([texts[i] for i in miss])
                    except (E.ModelUnavailable, E.ModelTimeout) as e:
                        db.rollback()
                        _finish(db, job_id, wid, "model_unavailable", f"inference ناموفق: {e}", stage="model_unavailable")
                        return
                    for i, v in zip(miss, new):
                        cached[keys[i]] = v
                        _vec_cache_put(db, job.project_id, batch[i].id, "article", model_id, mver, keys[i], hashes[i], v)
                avecs = [cached.get(k) for k in keys]
            inf_ms = (time.monotonic() - t0) * 1000.0
            inf_ms_total += inf_ms
            existing = {d.article_id: d for d in db.scalars(select(ScreeningDecision).where(
                ScreeningDecision.job_id == job_id, ScreeningDecision.article_id.in_([a.id for a in batch])))}
            db.execute(update(ScreeningDecision).where(ScreeningDecision.article_id.in_([a.id for a in batch]),
                                                       ScreeningDecision.stage == "title_abstract",
                                                       ScreeningDecision.job_id != job_id).values(is_current=False))
            for a, d, v in zip(batch, adicts, avecs):
                cursor = a.id
                try:
                    sem = None
                    if mm and v is not None:
                        sem = {"article_sim": E.cosine(qv, v), "range": prm["semantic_range"],
                               "criteria": {"inclusion": [E.cosine(c, v) for c in cvecs[:len(inc)]],
                                            "exclusion": [E.cosine(c, v) for c in cvecs[len(inc):]]}}
                    r = S.score_article(d, proto, semantic=sem, weights=prm["weights"], thresholds=prm["thresholds"],
                                        completeness_value=a.metadata_completeness or 0.0)
                    fields = dict(protocol_version=pr_row.version, stage="title_abstract", relevance_score=r["relevance_score"],
                                  semantic_similarity_score=r["semantic_similarity_score"], lexical_score=r["lexical_score"],
                                  criteria_match_score=r["criteria_match_score"], confidence_score_estimate=r["confidence_score_estimate"],
                                  category=r["category"], decision=r["decision"], reason_code=r["reason_code"],
                                  rationale=r["rationale"],
                                  evidence_json={"components": r["components"], "evidence": r["evidence"],
                                                 "weights_used": r["weights_used"],
                                                 "exclusion_flagged_criteria": r["exclusion_flagged_criteria"],
                                                 "semantic_used": sem is not None},
                                  missing_fields_json=r["missing_fields"], review_flags=r["review_flags"], method=method,
                                  model_id=model_id if (mm and sem is not None) else "", model_version=mver if sem is not None else "",
                                  algorithm_version=r["algorithm_version"], inference_ms=int(inf_ms / len(batch)), is_current=True)
                    ex = existing.get(a.id)
                    if ex:
                        for k, val in fields.items():
                            setattr(ex, k, val)
                    else:
                        db.add(ScreeningDecision(article_id=a.id, project_id=a.project_id, job_id=job_id, **fields))
                    a.relevance_score, a.confidence_estimate, a.category = r["relevance_score"], r["confidence_score_estimate"], r["category"]
                    a.ai_decision, a.rationale, a.review_flags = r["decision"], r["rationale"], r["review_flags"]
                    a.flags_text = "|" + "|".join(r["review_flags"]) + "|" if r["review_flags"] else ""
                    a.reason_code = r["reason_code"] if not a.human_decision else a.reason_code
                    a.final_decision = a.human_decision or r["decision"]
                    a.needs_review = (not a.human_decision) and (r["category"] == "D" or bool(set(r["review_flags"]) & set(REVIEW_FLAGS)))
                    a.screened_protocol_version, a.screened_at, a.last_job_id = pr_row.version, utcnow(), job_id
                except Exception:
                    failed += 1
                    log.exception("scoring failed for one record")
            done += len(batch)
            if not _cas(db, job_id, wid, progress_done=done, progress_failed=failed, cursor_id=cursor,
                        progress_percent=100.0 * done / max(total, 1), current_stage="screening"):
                db.rollback()
                return
            db.commit()
        run_info["avg_inference_ms_per_article"] = round(inf_ms_total / max(done, 1), 1)
        run_info["articles_failed"] = failed
        audit_event(db, job.project_id, job.user_id, "screening_completed",
                    {"job_id": job_id, "method": method, "articles": done, "failed": failed, "model_id": run_info["model_id"],
                     "model_version": mver})
        db.commit()
        _finish(db, job_id, wid, "completed", stage="completed", run_info=run_info, progress_total=total,
                progress_done=done, progress_percent=100.0)
    finally:
        db.close()
