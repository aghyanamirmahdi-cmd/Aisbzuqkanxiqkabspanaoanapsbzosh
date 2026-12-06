"""منطق دامنه SMART SCREEN روی دیتابیس: پروژه، پروتکل، import، مقالات، تصمیم انسانی، آمار/PRISMA، export، حذف.
مالکیت همیشه از user_id نشست (که router می‌دهد) اعمال می‌شود؛ هیچ شناسه‌ای بدون join به پروژهٔ کاربر خوانده نمی‌شود."""
import hashlib
import os
import re
import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.files.storage import get_storage

from . import exports as X
from . import parsers as P
from . import scoring as S
from .config import BACKENDS, SSConfig
from .models import (ACTIVE_JOB, ScreeningArticle, ScreeningAuditEvent, ScreeningDecision, ScreeningEmbedding, ScreeningExport,
                     ScreeningFile, ScreeningImport, ScreeningJob, ScreeningProject, ScreeningProtocol, ScreeningReviewAction,
                     ScreeningWorker)

DECISIONS = ("include", "exclude", "maybe", "uncertain")
REVIEW_FLAGS = ("low_confidence", "incomplete_metadata", "signal_disagreement", "ambiguous_exclusion", "insufficient_information")
WORKER_ONLINE_SECONDS = 60


# ───────────── عمومی ─────────────
def audit_event(db: Session, project_id: int | None, user_id: int | None, kind: str, meta: dict | None = None) -> None:
    db.add(ScreeningAuditEvent(project_id=project_id, user_id=user_id, kind=kind, meta=meta or {}))


def get_project(db: Session, user_id: int, pid: int) -> ScreeningProject:
    p = db.scalar(select(ScreeningProject).where(ScreeningProject.id == pid, ScreeningProject.user_id == user_id))
    if not p:
        raise HTTPException(404, "پروژه یافت نشد")
    return p


def get_article(db: Session, user_id: int, aid: int) -> ScreeningArticle:
    a = db.scalar(select(ScreeningArticle).join(ScreeningProject, ScreeningProject.id == ScreeningArticle.project_id)
                  .where(ScreeningArticle.id == aid, ScreeningProject.user_id == user_id))
    if not a:
        raise HTTPException(404, "مقاله یافت نشد")
    return a


def get_job(db: Session, user_id: int, jid: int) -> ScreeningJob:
    j = db.scalar(select(ScreeningJob).where(ScreeningJob.id == jid, ScreeningJob.user_id == user_id))
    if not j:
        raise HTTPException(404, "job یافت نشد")
    return j


def get_import(db: Session, user_id: int, iid: int) -> ScreeningImport:
    i = db.scalar(select(ScreeningImport).where(ScreeningImport.id == iid, ScreeningImport.user_id == user_id))
    if not i:
        raise HTTPException(404, "import یافت نشد")
    return i


def iso(d) -> str | None:
    return d.isoformat() + "Z" if d else None


def default_settings(cfg: SSConfig) -> dict:
    return {"model_backend": cfg.model_backend, "embedding_model": cfg.embedding_model, "batch_size": cfg.batch_size,
            "weights": dict(S.DEFAULT_WEIGHTS), "thresholds": {k: S.DEFAULT_THRESHOLDS[k] for k in ("A", "B", "C", "E")},
            "dup_fuzzy_threshold": 0.92, "allow_fallback": cfg.allow_fallback,
            "semantic_range": dict(S.DEFAULT_SEMANTIC_RANGE), "language": "fa"}


def effective_settings(p: ScreeningProject, cfg: SSConfig) -> dict:
    d = default_settings(cfg)
    st = p.settings or {}
    for k, v in st.items():
        if k in ("weights", "thresholds", "semantic_range") and isinstance(v, dict):
            d[k] = {**d[k], **v}
        else:
            d[k] = v
    return d


def validate_settings(patch: dict) -> dict:
    out: dict = {}
    if "model_backend" in patch:
        if patch["model_backend"] not in BACKENDS:
            raise HTTPException(422, "backend نامعتبر است")
        if patch["model_backend"] == "remote_worker":
            raise HTTPException(422, "backend «remote_worker» هنوز پیاده‌سازی نشده است")
        out["model_backend"] = patch["model_backend"]
    if "batch_size" in patch:
        out["batch_size"] = max(1, min(128, int(patch["batch_size"])))
    if "allow_fallback" in patch:
        out["allow_fallback"] = bool(patch["allow_fallback"])
    if "dup_fuzzy_threshold" in patch:
        v = float(patch["dup_fuzzy_threshold"])
        if not 0.8 <= v <= 1.0:
            raise HTTPException(422, "آستانهٔ شباهت عنوان باید بین ۰٫۸ و ۱ باشد")
        out["dup_fuzzy_threshold"] = v
    if "weights" in patch:
        w = {k: float(v) for k, v in (patch["weights"] or {}).items() if k in S.DEFAULT_WEIGHTS}
        if any(v < 0 or v > 1 for v in w.values()):
            raise HTTPException(422, "وزن‌ها باید بین ۰ و ۱ باشند")
        out["weights"] = w
    if "thresholds" in patch:
        t = {k: float(v) for k, v in (patch["thresholds"] or {}).items() if k in ("A", "B", "C", "E")}
        full = {**{k: S.DEFAULT_THRESHOLDS[k] for k in ("A", "B", "C", "E")}, **t}
        if not (0 <= full["E"] <= full["C"] <= full["B"] <= full["A"] <= 100):
            raise HTTPException(422, "ترتیب آستانه‌ها باید E ≤ C ≤ B ≤ A (۰..۱۰۰) باشد")
        out["thresholds"] = t
    return out


# ───────────── پروژه / پروتکل ─────────────
def project_dict(db: Session, p: ScreeningProject, cfg: SSConfig, with_counts: bool = True) -> dict:
    d = {"id": p.id, "title": p.title, "description": p.description, "status": p.status,
         "settings": effective_settings(p, cfg), "created_at": iso(p.created_at), "updated_at": iso(p.updated_at)}
    if with_counts:
        d["article_count"] = db.scalar(select(func.count(ScreeningArticle.id)).where(
            ScreeningArticle.project_id == p.id, ScreeningArticle.dup_status != "merged")) or 0
        j = db.scalar(select(ScreeningJob).where(ScreeningJob.project_id == p.id).order_by(ScreeningJob.id.desc()).limit(1))
        d["last_job"] = job_dict(j) if j else None
        pr = latest_protocol(db, p.id)
        d["protocol_version"] = pr.version if pr else None
        d["protocol_approved"] = bool(pr and pr.approved_at)
    return d


def latest_protocol(db: Session, pid: int) -> ScreeningProtocol | None:
    return db.scalar(select(ScreeningProtocol).where(ScreeningProtocol.project_id == pid)
                     .order_by(ScreeningProtocol.version.desc()).limit(1))


def protocol_dict(pr: ScreeningProtocol | None) -> dict:
    if not pr:
        return {"version": 0, "protocol": S.normalize_protocol({}), "approved_at": None, "created_at": None}
    return {"version": pr.version, "protocol": pr.protocol_json, "approved_at": iso(pr.approved_at), "created_at": iso(pr.created_at)}


def save_protocol(db: Session, project: ScreeningProject, user_id: int, data: dict, approve: bool) -> ScreeningProtocol:
    proto = S.normalize_protocol(data)
    cur = latest_protocol(db, project.id)
    if approve:
        errs = S.protocol_is_ready(proto)
        if errs:
            raise HTTPException(422, errs[0])
    if cur and cur.protocol_json == proto:
        if approve and not cur.approved_at:
            cur.approved_at = utcnow()
            audit_event(db, project.id, user_id, "protocol_approved", {"version": cur.version})
        db.commit()
        return cur
    ver = (cur.version if cur else 0) + 1
    pr = ScreeningProtocol(project_id=project.id, version=ver, protocol_json=proto, approved_at=utcnow() if approve else None)
    db.add(pr)
    project.updated_at = utcnow()
    audit_event(db, project.id, user_id, "protocol_updated", {"version": ver, "approved": approve})
    db.commit()
    return pr


# ───────────── فایل‌ها و سهمیه ─────────────
def used_bytes(db: Session, user_id: int) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(ScreeningFile.size), 0)).where(
        ScreeningFile.user_id == user_id, ScreeningFile.status == "stored")) or 0)


def safe_filename(name: str) -> str:
    base = os.path.basename((name or "file").replace("\\", "/"))
    base = re.sub(r"[^\w\-. ]", "_", base, flags=re.UNICODE).strip(" .")
    return (base or "file")[:120]


def _store(db: Session, user_id: int, project_id: int, filename: str, ftype: str, data: bytes) -> ScreeningFile:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    ext = re.sub(r"[^a-z0-9]", "", ext)[:8] or "bin"
    key = f"smart_screen/u{user_id}/p{project_id}/{uuid.uuid4().hex}.{ext}"
    get_storage().put(key, data)
    f = ScreeningFile(project_id=project_id, user_id=user_id, storage_key=key, filename=filename, file_type=ftype,
                      size=len(data), checksum=hashlib.sha256(data).hexdigest(), status="stored")
    db.add(f)
    db.flush()
    return f


def create_import(db: Session, user_id: int, project: ScreeningProject, filename: str, data: bytes, cfg: SSConfig):
    filename = safe_filename(filename)
    if len(data) > cfg.max_file_mb * 1024 * 1024:
        raise HTTPException(413, f"حداکثر حجم فایل برای SMART SCREEN {cfg.max_file_mb} مگابایت است")
    if not data.strip():
        raise HTTPException(422, "فایل خالی است")
    try:
        fmt = P.detect_format(filename, data)
    except P.ParseError as e:
        raise HTTPException(422, str(e))
    if used_bytes(db, user_id) + len(data) > cfg.user_quota_mb * 1024 * 1024:
        raise HTTPException(413, "سهمیهٔ فضای SMART SCREEN شما پر است")
    f = _store(db, user_id, project.id, filename, "import", data)
    imp = ScreeningImport(project_id=project.id, user_id=user_id, file_id=f.id, filename=filename, format=fmt, status="queued")
    db.add(imp)
    db.flush()
    job = ScreeningJob(project_id=project.id, user_id=user_id, job_type="import", status="queued", import_id=imp.id,
                       current_stage="queued", params={"filename": filename})
    db.add(job)
    audit_event(db, project.id, user_id, "import_started", {"import_id": imp.id, "filename": filename, "format": fmt, "size": len(data),
                                                           "sha256": f.checksum})
    db.commit()
    return imp, job


def import_dict(i: ScreeningImport) -> dict:
    return {"id": i.id, "project_id": i.project_id, "filename": i.filename, "format": i.format, "status": i.status,
            "total_records": i.total_records, "processed_records": i.processed_records, "imported_records": i.imported_records,
            "failed_records": i.failed_records, "duplicate_records": i.duplicate_records,
            "possible_duplicate_records": i.possible_duplicate_records, "error_summary": (i.error_summary or [])[:50],
            "warnings": i.warnings or [], "preview": i.preview or [], "encoding": i.encoding,
            "created_at": iso(i.created_at), "completed_at": iso(i.completed_at)}


# ───────────── job / worker ─────────────
def job_dict(j: ScreeningJob | None) -> dict | None:
    if not j:
        return None
    return {"id": j.id, "project_id": j.project_id, "job_type": j.job_type, "status": j.status, "import_id": j.import_id,
            "progress_total": j.progress_total, "progress_done": j.progress_done, "progress_failed": j.progress_failed,
            "progress_percent": round(j.progress_percent or 0, 1), "current_stage": j.current_stage,
            "error_summary": j.error_summary, "attempts": j.attempts, "started_at": iso(j.started_at),
            "heartbeat_at": iso(j.heartbeat_at), "completed_at": iso(j.completed_at), "created_at": iso(j.created_at),
            "backend": (j.params or {}).get("backend"), "protocol_version": (j.params or {}).get("protocol_version"),
            "run_info": j.run_info or {}}


def worker_summary(db: Session, staff: bool = False) -> dict:
    now = utcnow()
    rows = db.scalars(select(ScreeningWorker).order_by(ScreeningWorker.last_heartbeat.desc()).limit(20)).all()
    out = []
    for w in rows:
        online = (now - w.last_heartbeat).total_seconds() <= WORKER_ONLINE_SECONDS
        d = {"worker_id": w.worker_id, "mode": w.mode, "online": online, "backend": w.backend, "model_id": w.model_id,
             "model_version": w.model_version, "model_loaded": w.model_loaded, "last_heartbeat": iso(w.last_heartbeat),
             "last_job_at": iso(w.last_job_at), "jobs_done": w.jobs_done}
        if staff:
            d.update(last_error=w.last_error, hostname=w.hostname)
        out.append(d)
    return {"workers": out, "any_online": any(w["online"] for w in out),
            "model_worker_online": any(w["online"] and w["mode"] == "standalone" for w in out),
            "embedded_online": any(w["online"] and w["mode"] == "embedded" for w in out)}


def worker_message(db: Session, backend: str) -> str:
    s = worker_summary(db)
    if backend == "lexical_only":
        if s["any_online"]:
            return ""
        return "هیچ worker متصل نیست؛ job در صف می‌ماند تا worker (یا worker جاسازی‌شده) شروع به کار کند."
    if s["model_worker_online"]:
        return ""
    return ("هیچ worker مجهز به مدل متصل نیست؛ job در صف می‌ماند. worker را اجرا کنید "
            "(python -m app.modules.impl.smart_screen.worker) یا برای این پروژه backend «lexical_only» را انتخاب کنید.")


def enqueue_screen(db: Session, user_id: int, project: ScreeningProject, cfg: SSConfig, backend: str | None = None,
                   scope: str = "all") -> tuple[ScreeningJob, str]:
    pr = latest_protocol(db, project.id)
    if not pr or not pr.approved_at:
        raise HTTPException(409, "پروتکل باید پیش از غربالگری توسط شما تأیید شود")
    if db.scalar(select(ScreeningJob.id).where(ScreeningJob.project_id == project.id, ScreeningJob.job_type == "screen",
                                               ScreeningJob.status.in_(ACTIVE_JOB)).limit(1)):
        raise HTTPException(409, "یک job غربالگری فعال/متوقف برای این پروژه وجود دارد")
    if db.scalar(select(ScreeningJob.id).where(ScreeningJob.project_id == project.id, ScreeningJob.job_type == "import",
                                               ScreeningJob.status.in_(("queued", "running"))).limit(1)):
        raise HTTPException(409, "ابتدا ورود فایل‌های در جریان باید تمام شود")
    n = db.scalar(select(func.count(ScreeningArticle.id)).where(ScreeningArticle.project_id == project.id,
                                                                  ScreeningArticle.dup_status != "merged")) or 0
    if n == 0:
        raise HTTPException(409, "پروژه مقاله‌ای برای غربالگری ندارد")
    st = effective_settings(project, cfg)
    backend = backend or st["model_backend"]
    if backend not in BACKENDS:
        raise HTTPException(422, "backend نامعتبر است")
    if backend == "remote_worker":
        raise HTTPException(422, "backend «remote_worker» هنوز پیاده‌سازی نشده است")
    model_id = st["embedding_model"] if backend == "e5_local" else (
        "allenai/specter2_base" if backend == "specter2_local" else "")
    params = {"backend": backend, "embedding_model": model_id, "protocol_version": pr.version, "stage": "title_abstract",
              "weights": {**S.DEFAULT_WEIGHTS, **st["weights"]},
              "thresholds": {**S.DEFAULT_THRESHOLDS, **st["thresholds"]},
              "semantic_range": st["semantic_range"].get(backend) or [0.74, 0.88], "batch_size": st["batch_size"],
              "allow_fallback": bool(st["allow_fallback"]), "scope": scope}
    job = ScreeningJob(project_id=project.id, user_id=user_id, job_type="screen", status="queued", params=params,
                       progress_total=n, current_stage="queued")
    db.add(job)
    db.flush()
    audit_event(db, project.id, user_id, "screening_started", {"job_id": job.id, "backend": backend, "protocol_version": pr.version,
                                                              "weights": params["weights"], "thresholds": params["thresholds"]})
    db.commit()
    return job, worker_message(db, backend)


def job_control(db: Session, job: ScreeningJob, action: str, user_id: int) -> ScreeningJob:
    st = job.status
    if action == "pause":
        if st not in ("queued", "running"):
            raise HTTPException(409, "فقط jobهای در صف یا در حال اجرا قابل توقف‌اند")
        new = "paused"
    elif action == "resume":
        if st not in ("paused", "model_unavailable", "failed"):
            raise HTTPException(409, "این job قابل ادامه نیست")
        if st == "failed" and job.attempts >= 5:
            raise HTTPException(409, "تعداد تلاش‌های مجاز (۵) تمام شده است")
        new = "queued"
    elif action == "cancel":
        if st not in ("queued", "running", "paused", "model_unavailable", "failed"):
            raise HTTPException(409, "این job قابل لغو نیست")
        new = "cancelled"
    else:
        raise HTTPException(404, "عمل نامعتبر")
    r = db.execute(update(ScreeningJob).where(ScreeningJob.id == job.id, ScreeningJob.status == st).values(
        status=new, error_summary="" if action == "resume" else job.error_summary,
        current_stage={"paused": "paused", "queued": "queued", "cancelled": "cancelled"}[new],
        completed_at=utcnow() if new == "cancelled" else None))
    if r.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "وضعیت job هم‌زمان تغییر کرد؛ دوباره تلاش کنید")
    if new == "cancelled" and job.job_type == "import" and job.import_id:
        db.execute(update(ScreeningImport).where(ScreeningImport.id == job.import_id, ScreeningImport.status != "completed")
                   .values(status="cancelled"))
    audit_event(db, job.project_id, user_id, f"job_{action}", {"job_id": job.id, "previous": st})
    db.commit()
    db.refresh(job)
    return job


# ───────────── مقالات ─────────────
def _like(s: str) -> str:
    return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


SORTS = {"relevance": ScreeningArticle.relevance_score, "confidence": ScreeningArticle.confidence_estimate,
         "year": ScreeningArticle.publication_year, "title": ScreeningArticle.title, "id": ScreeningArticle.id,
         "category": ScreeningArticle.category}


def article_conditions(project_id: int, f: dict) -> list:
    c = [ScreeningArticle.project_id == project_id]
    ds = f.get("dup_status")
    if ds:
        c.append(ScreeningArticle.dup_status == ds)
    elif not f.get("include_merged"):
        c.append(ScreeningArticle.dup_status != "merged")
    if f.get("q"):
        pat = _like(f["q"].strip()[:200])
        c.append(or_(ScreeningArticle.title.ilike(pat, escape="\\"), ScreeningArticle.doi.ilike(pat, escape="\\"),
                     ScreeningArticle.pmid.ilike(pat, escape="\\"), ScreeningArticle.journal.ilike(pat, escape="\\")))
    if f.get("category"):
        c.append(ScreeningArticle.category.in_([x for x in f["category"].upper() if x in "ABCDE"] or ["Z"]))
    if f.get("decision"):
        if f["decision"] == "unscreened":
            c.append(ScreeningArticle.final_decision.is_(None))
        else:
            c.append(ScreeningArticle.final_decision == f["decision"])
    if f.get("has_abstract") is not None:
        c.append(ScreeningArticle.has_abstract.is_(bool(f["has_abstract"])))
    if f.get("needs_review") is not None:
        c.append(ScreeningArticle.needs_review.is_(bool(f["needs_review"])))
    if f.get("year_from"):
        c.append(ScreeningArticle.publication_year >= f["year_from"])
    if f.get("year_to"):
        c.append(ScreeningArticle.publication_year <= f["year_to"])
    if f.get("min_score") is not None:
        c.append(ScreeningArticle.relevance_score >= f["min_score"])
    if f.get("max_score") is not None:
        c.append(ScreeningArticle.relevance_score <= f["max_score"])
    if f.get("flag"):
        c.append(ScreeningArticle.flags_text.like(f"%|{re.sub(r'[^a-z_]', '', f['flag'])}|%"))
    if f.get("human") is not None:
        c.append(ScreeningArticle.human_decision.is_not(None) if f["human"] else ScreeningArticle.human_decision.is_(None))
    return c


def list_articles(db: Session, project_id: int, f: dict, sort: str, order: str, page: int, page_size: int) -> dict:
    cond = article_conditions(project_id, f)
    total = db.scalar(select(func.count(ScreeningArticle.id)).where(*cond)) or 0
    col = SORTS.get(sort, ScreeningArticle.relevance_score)
    ob = col.asc() if order == "asc" else col.desc()
    ob = ob.nulls_last() if sort in ("relevance", "confidence", "year") else ob
    rows = db.scalars(select(ScreeningArticle).where(*cond).order_by(ob, ScreeningArticle.id.asc())
                      .limit(page_size).offset((page - 1) * page_size)).all()
    return {"items": [article_summary(a) for a in rows], "total": total, "page": page, "page_size": page_size}


def article_summary(a: ScreeningArticle) -> dict:
    return {"id": a.id, "title": a.title, "journal": a.journal, "publication_year": a.publication_year, "doi": a.doi, "pmid": a.pmid,
            "pmcid": a.pmcid, "has_abstract": a.has_abstract, "relevance_score": a.relevance_score,
            "confidence_estimate": a.confidence_estimate, "category": a.category, "ai_decision": a.ai_decision,
            "human_decision": a.human_decision, "final_decision": a.final_decision, "reason_code": a.reason_code,
            "review_flags": a.review_flags or [], "needs_review": a.needs_review, "dup_status": a.dup_status,
            "duplicate_of_id": a.duplicate_of_id, "dup_similarity": a.dup_similarity,
            "metadata_completeness": a.metadata_completeness, "full_text": False}


def article_detail(db: Session, a: ScreeningArticle) -> dict:
    d = article_summary(a)
    decs = db.scalars(select(ScreeningDecision).where(ScreeningDecision.article_id == a.id)
                      .order_by(ScreeningDecision.id.desc()).limit(20)).all()
    acts = db.scalars(select(ScreeningReviewAction).where(ScreeningReviewAction.article_id == a.id)
                      .order_by(ScreeningReviewAction.id.desc()).limit(50)).all()
    d.update(abstract=a.abstract, authors=a.authors or [], keywords=a.keywords or [], publication_type=a.publication_type or [],
             language=a.language, volume=a.volume, issue=a.issue, pages=a.pages, url=a.url, publication_date=a.publication_date,
             affiliations=a.affiliations or [], source_database=a.source_database, warnings=a.warnings or [],
             sources=a.sources or [], rationale=a.rationale, screened_protocol_version=a.screened_protocol_version,
             screened_at=iso(a.screened_at), external_info=a.external_info or {},
             links={"doi": f"https://doi.org/{a.doi}" if a.doi else None,
                    "pubmed": f"https://pubmed.ncbi.nlm.nih.gov/{a.pmid}/" if a.pmid else None,
                    "pmc": f"https://www.ncbi.nlm.nih.gov/pmc/articles/{a.pmcid}/" if a.pmcid else None},
             decisions=[{"id": x.id, "job_id": x.job_id, "stage": x.stage, "protocol_version": x.protocol_version,
                         "relevance_score": x.relevance_score, "semantic_similarity_score": x.semantic_similarity_score,
                         "lexical_score": x.lexical_score, "criteria_match_score": x.criteria_match_score,
                         "confidence_score_estimate": x.confidence_score_estimate, "category": x.category,
                         "decision": x.decision, "reason_code": x.reason_code, "rationale": x.rationale,
                         "evidence": x.evidence_json, "missing_fields": x.missing_fields_json, "review_flags": x.review_flags,
                         "method": x.method, "model_id": x.model_id, "model_version": x.model_version,
                         "algorithm_version": x.algorithm_version, "is_current": x.is_current, "created_at": iso(x.created_at)}
                        for x in decs],
             review_actions=[{"id": r.id, "user_id": r.user_id, "previous_decision": r.previous_decision,
                              "new_decision": r.new_decision, "reason": r.reason, "notes": r.notes,
                              "created_at": iso(r.created_at)} for r in acts])
    # استخراج اطلاعات چکیده با شاهد (محاسبهٔ سبک؛ بدون مدل)
    pr = latest_protocol(db, a.project_id)
    try:
        d["abstract_extraction"] = S.extract_abstract_info(
            {"title": a.title, "abstract": a.abstract, "keywords": a.keywords or [], "publication_type": a.publication_type or []},
            (pr.protocol_json if pr else S.normalize_protocol({})))
    except Exception:
        d["abstract_extraction"] = {}
    return d


def set_human_decision(db: Session, a: ScreeningArticle, user_id: int, decision: str | None, reason: str, notes: str,
                       reason_code: str | None = None) -> ScreeningArticle:
    """تصمیم انسانی؛ هیچ داده‌ای حذف نمی‌شود. decision=None یعنی بازگشت به پیشنهاد AI."""
    if decision is not None and decision not in DECISIONS:
        raise HTTPException(422, "تصمیم نامعتبر است")
    if decision is not None and not (reason or "").strip():
        raise HTTPException(422, "ثبت دلیل برای تغییر تصمیم الزامی است")
    if reason_code and reason_code not in S.REASONS:
        raise HTTPException(422, "کد دلیل نامعتبر است")
    prev = a.final_decision
    db.add(ScreeningReviewAction(article_id=a.id, project_id=a.project_id, user_id=user_id, previous_decision=prev,
                                 new_decision=decision, previous_category=a.category, reason=(reason or "")[:300],
                                 notes=(notes or "")[:4000]))
    a.human_decision = decision
    a.final_decision = decision or a.ai_decision
    if decision == "exclude":
        a.reason_code = reason_code or a.reason_code or "other"
    elif decision is not None:
        a.reason_code = None
    elif decision is None:
        a.needs_review = bool(a.category == "D" or set(a.review_flags or []) & set(REVIEW_FLAGS))
    if decision is not None:
        a.needs_review = False
    audit_event(db, a.project_id, user_id, "manual_decision_changed",
                {"article_id": a.id, "previous": prev, "new": decision, "reason": (reason or "")[:300]})
    db.commit()
    return a


def merge_articles(db: Session, user_id: int, dup: ScreeningArticle, keep_id: int) -> ScreeningArticle:
    """ادغام دستی رکورد «احتمالی تکراری» در رکورد اصلی؛ شناسه‌ها/منابع حفظ می‌شود، رکورد ادغام‌شده حذف نمی‌شود."""
    if dup.id == keep_id:
        raise HTTPException(422, "رکورد را نمی‌توان در خودش ادغام کرد")
    keep = get_article(db, user_id, keep_id)
    if keep.project_id != dup.project_id or keep.dup_status == "merged":
        raise HTTPException(422, "رکورد مقصد معتبر نیست")
    snap = {"article_id": dup.id, "doi": dup.doi, "pmid": dup.pmid, "pmcid": dup.pmcid, "import_id": dup.import_id,
            "record_index": dup.record_index, "title": dup.title[:300], "merged_manually": True}
    keep.sources = list(keep.sources or []) + [snap] + list(dup.sources or [])
    for k in ("doi", "pmid", "pmcid"):
        v = getattr(dup, k)
        if v and not getattr(keep, k):
            setattr(dup, k, None)           # ابتدا آزاد کردن شناسه از رکورد ادغام‌شده (UNIQUE)
            db.flush()
            setattr(keep, k, v)
        elif v:
            setattr(dup, k, None)
    for k in ("abstract", "journal", "url", "language"):
        if not getattr(keep, k) and getattr(dup, k):
            setattr(keep, k, getattr(dup, k))
    keep.has_abstract = len((keep.abstract or "").strip()) >= 40
    dup.dup_status, dup.duplicate_of_id = "merged", keep.id
    dup.needs_review = False
    audit_event(db, dup.project_id, user_id, "deduplication", {"kind": "manual_merge", "merged": dup.id, "into": keep.id})
    db.commit()
    return keep


# ───────────── آمار و PRISMA ─────────────
def prisma_counts(db: Session, pid: int) -> dict:
    A = ScreeningArticle
    imp = db.execute(select(func.coalesce(func.sum(ScreeningImport.total_records), 0),
                            func.coalesce(func.sum(ScreeningImport.failed_records), 0),
                            func.coalesce(func.sum(ScreeningImport.duplicate_records), 0),
                            func.count(ScreeningImport.id)).where(ScreeningImport.project_id == pid,
                                                                  ScreeningImport.status == "completed")).one()
    has_import = imp[3] > 0
    live = [A.project_id == pid, A.dup_status != "merged"]
    screened = db.scalar(select(func.count(A.id)).where(*live, A.screened_protocol_version.is_not(None))) or 0
    excl = db.execute(select(func.coalesce(A.reason_code, "other"), func.count(A.id)).where(
        *live, A.final_decision == "exclude").group_by(func.coalesce(A.reason_code, "other"))).all()
    ex_total = sum(n for _, n in excl)
    return {
        "identified": int(imp[0]) if has_import else None, "parse_failed": int(imp[1]) if has_import else None,
        "duplicates_removed": int(imp[2]) if has_import else None,
        "merged_manually": db.scalar(select(func.count(A.id)).where(A.project_id == pid, A.dup_status == "merged")) or 0,
        "possible_duplicates_open": db.scalar(select(func.count(A.id)).where(A.project_id == pid, A.dup_status == "possible")) or 0,
        "screened_ta": screened if screened else None, "excluded_ta": ex_total if screened else None,
        "excluded_ta_by_reason": {k: n for k, n in excl} if screened else {},
        "uncertain_ta": (db.scalar(select(func.count(A.id)).where(*live, A.final_decision == "uncertain")) or 0) if screened else None,
        "reports_sought": None, "fulltext_assessed": None, "fulltext_excluded_by_reason": None, "included": None,
    }


def statistics(db: Session, pid: int) -> dict:
    A = ScreeningArticle
    live = [A.project_id == pid, A.dup_status != "merged"]
    by_cat = dict(db.execute(select(func.coalesce(A.category, "-"), func.count(A.id)).where(*live)
                             .group_by(func.coalesce(A.category, "-"))).all())
    by_dec = dict(db.execute(select(func.coalesce(A.final_decision, "unscreened"), func.count(A.id)).where(*live)
                             .group_by(func.coalesce(A.final_decision, "unscreened"))).all())
    jobs = dict(db.execute(select(ScreeningJob.status, func.count(ScreeningJob.id)).where(ScreeningJob.project_id == pid)
                           .group_by(ScreeningJob.status)).all())
    prisma = X.build_prisma(prisma_counts(db, pid))
    return {"total": db.scalar(select(func.count(A.id)).where(*live)) or 0, "by_category": by_cat, "by_decision": by_dec,
            "with_abstract": db.scalar(select(func.count(A.id)).where(*live, A.has_abstract.is_(True))) or 0,
            "needs_review": db.scalar(select(func.count(A.id)).where(*live, A.needs_review.is_(True))) or 0,
            "human_reviewed": db.scalar(select(func.count(A.id)).where(*live, A.human_decision.is_not(None))) or 0,
            "possible_duplicates": prisma["possible_duplicates_pending_review"], "jobs": jobs, "prisma": prisma,
            "prisma_problems": X.prisma_problems(prisma),
            "confidence_note": "اطمینان تخمینی کالیبره نشده است و احتمال آماری صحت نیست."}


# ───────────── export ─────────────
EXPORT_FORMATS = {"csv": ("text/csv; charset=utf-8", "csv"), "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
                  "ris": ("application/x-research-info-systems", "ris"), "nbib": ("application/x-nbib", "nbib"),
                  "json": ("application/json", "json"), "prisma": ("application/json", "json")}


def _export_rows(db: Session, project: ScreeningProject, f: dict) -> list[dict]:
    cond = article_conditions(project.id, f)
    arts = db.scalars(select(ScreeningArticle).where(*cond).order_by(ScreeningArticle.relevance_score.desc().nulls_last(),
                                                                       ScreeningArticle.id)).all()
    ids = [a.id for a in arts]
    cur: dict[int, ScreeningDecision] = {}
    for i in range(0, len(ids), 500):
        for d in db.scalars(select(ScreeningDecision).where(ScreeningDecision.article_id.in_(ids[i:i + 500]),
                                                            ScreeningDecision.is_current.is_(True))):
            cur[d.article_id] = d
    rows = []
    for a in arts:
        d = cur.get(a.id)
        rows.append({
            "id": a.id, "title": a.title, "abstract": a.abstract, "authors": a.authors or [], "journal": a.journal,
            "publication_year": a.publication_year, "doi": a.doi, "pmid": a.pmid, "pmcid": a.pmcid, "url": a.url,
            "keywords": a.keywords or [], "publication_type": a.publication_type or [], "language": a.language,
            "category": a.category, "final_decision": a.final_decision, "ai_decision": a.ai_decision,
            "human_decision": a.human_decision, "relevance_score": a.relevance_score,
            "confidence_estimate_uncalibrated": a.confidence_estimate,
            "semantic_similarity_score": d.semantic_similarity_score if d else None, "lexical_score": d.lexical_score if d else None,
            "criteria_match_score": d.criteria_match_score if d else None, "reason_code": a.reason_code, "rationale": a.rationale,
            "review_flags": a.review_flags or [], "missing_fields": (d.missing_fields_json if d else []) or [],
            "duplicate_status": a.dup_status, "model_id": d.model_id if d else "", "model_version": d.model_version if d else "",
            "algorithm_version": d.algorithm_version if d else "", "protocol_version": a.screened_protocol_version,
            "source_files": sorted({s.get("filename") for s in (a.sources or []) if s.get("filename")}),
        })
    return rows


def create_export(db: Session, user_id: int, project: ScreeningProject, cfg: SSConfig, fmt: str, flt: dict) -> ScreeningExport:
    if fmt not in EXPORT_FORMATS:
        raise HTTPException(422, "فرمت خروجی نامعتبر است")
    rows = _export_rows(db, project, flt) if fmt != "prisma" else []
    prisma = X.build_prisma(prisma_counts(db, project.id))
    meta = {"project": project.title, "generated_at": iso(utcnow()), "filter": flt,
            "note": "relevance_score ارتباط با سؤال پژوهش است، نه کیفیت علمی؛ confidence_estimate کالیبره نشده است."}
    if fmt == "csv":
        data = X.to_csv(rows)
    elif fmt == "xlsx":
        data = X.to_xlsx(rows, prisma)
    elif fmt == "ris":
        data = X.to_ris(rows)
    elif fmt == "nbib":
        data = X.to_nbib(rows)
    elif fmt == "json":
        data = X.to_json(rows, meta)
    else:
        import json
        data = json.dumps({"prisma": prisma, "problems": X.prisma_problems(prisma), "meta": meta}, ensure_ascii=False, indent=1).encode()
    if used_bytes(db, user_id) + len(data) > cfg.user_quota_mb * 1024 * 1024:
        raise HTTPException(413, "سهمیهٔ فضای SMART SCREEN شما پر است؛ خروجی‌های قدیمی را حذف کنید")
    name = f"smart-screen-{project.id}-{utcnow().strftime('%Y%m%d-%H%M%S')}.{EXPORT_FORMATS[fmt][1]}"
    f = _store(db, user_id, project.id, name, "export", data)
    ex = ScreeningExport(project_id=project.id, user_id=user_id, file_id=f.id, format=fmt, scope=flt, row_count=len(rows))
    db.add(ex)
    audit_event(db, project.id, user_id, "export_created", {"format": fmt, "rows": len(rows), "filter": flt})
    db.commit()
    return ex


def export_dict(ex: ScreeningExport, f: ScreeningFile | None) -> dict:
    return {"id": ex.id, "project_id": ex.project_id, "format": ex.format, "scope": ex.scope, "status": ex.status,
            "row_count": ex.row_count, "created_at": iso(ex.created_at), "filename": f.filename if f else None,
            "size": f.size if f else None}


# ───────────── حذف ─────────────
def delete_project(db: Session, user_id: int, project: ScreeningProject) -> None:
    """حذف کامل پروژه: فایل‌های ذخیره‌شده، تمام جدول‌های وابسته (به‌صورت صریح؛ مستقل از FK pragma)، و ثبت رویداد."""
    pid, title = project.id, project.title
    storage = get_storage()
    files = db.scalars(select(ScreeningFile).where(ScreeningFile.project_id == pid)).all()
    nfiles = 0
    for f in files:
        if f.status == "stored":
            try:
                storage.delete(f.storage_key)
                nfiles += 1
            except Exception:
                pass
    for M in (ScreeningEmbedding, ScreeningDecision, ScreeningReviewAction, ScreeningExport, ScreeningFile):
        db.execute(delete(M).where(M.project_id == pid))
    db.execute(delete(ScreeningArticle).where(ScreeningArticle.project_id == pid))
    for M in (ScreeningImport, ScreeningJob, ScreeningProtocol, ScreeningAuditEvent):
        db.execute(delete(M).where(M.project_id == pid))
    db.delete(project)
    db.flush()
    audit_event(db, None, user_id, "project_deleted", {"project_id": pid, "title": title[:200], "files_deleted": nfiles})
    db.commit()


def read_file(db: Session, user_id: int, file_id: int) -> tuple[ScreeningFile, bytes]:
    f = db.scalar(select(ScreeningFile).where(ScreeningFile.id == file_id, ScreeningFile.user_id == user_id,
                                              ScreeningFile.status == "stored"))
    if not f:
        raise HTTPException(404, "فایل یافت نشد")
    try:
        return f, get_storage().get(f.storage_key)
    except FileNotFoundError:
        raise HTTPException(404, "فایل دیگر در دسترس نیست")


def delete_export(db: Session, user_id: int, ex: ScreeningExport) -> None:
    f = db.get(ScreeningFile, ex.file_id) if ex.file_id else None
    if f and f.status == "stored":
        try:
            get_storage().delete(f.storage_key)
        except Exception:
            pass
        f.status = "deleted"
        f.size = 0
    audit_event(db, ex.project_id, user_id, "file_deleted", {"export_id": ex.id})
    db.delete(ex)
    db.commit()
