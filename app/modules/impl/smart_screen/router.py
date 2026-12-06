"""API ماژول SMART SCREEN: /api/m/smart-screen/*
همهٔ endpointها با require_module("smart_screen") محافظت می‌شوند؛ مالکیت با user_id نشست در هر query اعمال می‌شود.
هیچ inference سنگینی در چرخهٔ HTTP انجام نمی‌شود؛ API فقط job می‌سازد/مدیریت می‌کند."""
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import rate_limit
from app.modules.access import require_module
from app.users.models import ADMIN, OWNER, ROLE_RANK, User

from . import service as V
from .config import load_config
from .models import ScreeningArticle, ScreeningExport, ScreeningFile, ScreeningImport, ScreeningJob, ScreeningProject

router = APIRouter(prefix="/api/m/smart-screen", tags=["smart-screen"])
dep = require_module("smart_screen")
MAX_PROJECTS = 50


class ProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)


class ProjectPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=4000)
    settings: dict[str, Any] | None = None


class ProtocolIn(BaseModel):
    protocol: dict[str, Any]
    approve: bool = False


class ScreenIn(BaseModel):
    backend: str | None = Field(None, max_length=20)


class DecisionIn(BaseModel):
    decision: str | None = Field(None, max_length=12)
    reason: str = Field("", max_length=300)
    reason_code: str | None = Field(None, max_length=60)
    notes: str = Field("", max_length=4000)


class BulkIn(BaseModel):
    article_ids: list[int] = Field(min_length=1, max_length=500)
    decision: str | None = Field(None, max_length=12)
    reason: str = Field("", max_length=300)
    reason_code: str | None = Field(None, max_length=60)


class MergeIn(BaseModel):
    into: int


class ExportIn(BaseModel):
    format: str = Field(max_length=10)
    category: str | None = Field(None, max_length=5)
    decision: str | None = Field(None, max_length=12)
    needs_review: bool | None = None
    include_merged: bool = False


def _own(db, user, pid) -> ScreeningProject:
    return V.get_project(db, user.id, pid)


def _cfg():
    cfg = load_config()
    if not cfg.enabled:
        raise HTTPException(403, "SMART SCREEN توسط مدیر غیرفعال شده است")
    return cfg


# ───────────── پروژه‌ها ─────────────
@router.get("/config")
def config(user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _cfg()
    return {"backends": ["e5_local", "specter2_local", "lexical_only"], "default_backend": c.model_backend,
            "embedding_model": c.embedding_model, "max_file_mb": c.max_file_mb, "max_import_records": c.max_import_records,
            "user_quota_mb": c.user_quota_mb, "formats": ["nbib", "xml", "ris", "csv", "bib", "json", "txt"],
            "export_formats": list(V.EXPORT_FORMATS), "pdf_enabled": False, "ocr_enabled": False,
            "reason_codes": list(V.S.REASONS), "default_weights": V.S.DEFAULT_WEIGHTS,
            "default_thresholds": {k: V.S.DEFAULT_THRESHOLDS[k] for k in ("A", "B", "C", "E")},
            "used_bytes": V.used_bytes(db, user.id)}


@router.get("/worker-status")
def worker_status(user: User = Depends(dep), db: Session = Depends(get_db)):
    staff = ROLE_RANK[user.role] >= ROLE_RANK[ADMIN] or user.role == OWNER
    return V.worker_summary(db, staff=staff)


@router.get("/projects")
def list_projects(user: User = Depends(dep), db: Session = Depends(get_db)):
    c = load_config()
    rows = db.scalars(select(ScreeningProject).where(ScreeningProject.user_id == user.id).order_by(ScreeningProject.id.desc())).all()
    return [V.project_dict(db, p, c) for p in rows]


@router.post("/projects", status_code=201)
def create_project(body: ProjectIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _cfg()
    rate_limit(f"ss:create:{user.id}", 30, 3600)
    if (db.scalar(select(func.count(ScreeningProject.id)).where(ScreeningProject.user_id == user.id)) or 0) >= MAX_PROJECTS:
        raise HTTPException(422, f"حداکثر {MAX_PROJECTS} پروژه مجاز است")
    p = ScreeningProject(user_id=user.id, title=body.title.strip(), description=body.description.strip())
    db.add(p)
    db.flush()
    V.audit_event(db, p.id, user.id, "project_created", {"title": p.title[:200]})
    db.commit()
    return V.project_dict(db, p, c)


@router.get("/projects/{project_id}")
def get_project(project_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    return V.project_dict(db, _own(db, user, project_id), load_config())


@router.patch("/projects/{project_id}")
def patch_project(project_id: int, body: ProjectPatch, user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _cfg()
    p = _own(db, user, project_id)
    if body.title is not None:
        p.title = body.title.strip()
    if body.description is not None:
        p.description = body.description.strip()
    if body.settings is not None:
        p.settings = {**(p.settings or {}), **V.validate_settings(body.settings)}
        V.audit_event(db, p.id, user.id, "settings_updated", {"keys": list(body.settings)[:20]})
    db.commit()
    return V.project_dict(db, p, c)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    V.delete_project(db, user.id, _own(db, user, project_id))
    return Response(status_code=204)


@router.get("/projects/{project_id}/protocol")
def get_protocol(project_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    p = _own(db, user, project_id)
    return V.protocol_dict(V.latest_protocol(db, p.id))


@router.put("/projects/{project_id}/protocol")
def put_protocol(project_id: int, body: ProtocolIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    _cfg()
    p = _own(db, user, project_id)
    return V.protocol_dict(V.save_protocol(db, p, user.id, body.protocol, body.approve))


# ───────────── import ─────────────
@router.post("/projects/{project_id}/imports", status_code=202)
async def upload_import(project_id: int, file: UploadFile = File(...), user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _cfg()
    p = _own(db, user, project_id)
    rate_limit(f"ss:import:{user.id}", 40, 3600)
    limit = c.max_file_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"حداکثر حجم فایل برای SMART SCREEN {c.max_file_mb} مگابایت است")
    imp, job = V.create_import(db, user.id, p, file.filename or "file", data, c)
    return {"import": V.import_dict(imp), "job": V.job_dict(job), "message": V.worker_message(db, "lexical_only")}


@router.get("/projects/{project_id}/imports")
def list_imports(project_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    p = _own(db, user, project_id)
    return [V.import_dict(i) for i in db.scalars(select(ScreeningImport).where(ScreeningImport.project_id == p.id)
                                                 .order_by(ScreeningImport.id.desc()).limit(200))]


@router.get("/imports/{import_id}")
def get_import(import_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    i = V.get_import(db, user.id, import_id)
    job = db.scalar(select(ScreeningJob).where(ScreeningJob.import_id == i.id).order_by(ScreeningJob.id.desc()).limit(1))
    return {**V.import_dict(i), "job": V.job_dict(job)}


# ───────────── jobs ─────────────
@router.post("/projects/{project_id}/jobs/screen", status_code=202)
def start_screen(project_id: int, body: ScreenIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _cfg()
    p = _own(db, user, project_id)
    rate_limit(f"ss:screen:{user.id}", 20, 3600)
    job, msg = V.enqueue_screen(db, user.id, p, c, body.backend)
    return {"job": V.job_dict(job), "message": msg}


@router.get("/projects/{project_id}/jobs")
def list_jobs(project_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    p = _own(db, user, project_id)
    return [V.job_dict(j) for j in db.scalars(select(ScreeningJob).where(ScreeningJob.project_id == p.id)
                                              .order_by(ScreeningJob.id.desc()).limit(50))]


@router.get("/jobs/{job_id}")
def get_job(job_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    j = V.get_job(db, user.id, job_id)
    d = V.job_dict(j)
    d["worker"] = {"any_online": V.worker_summary(db)["any_online"]}
    d["message"] = V.worker_message(db, (j.params or {}).get("backend", "lexical_only")) if j.status == "queued" else ""
    return d


@router.post("/jobs/{job_id}/{action}")
def job_action(job_id: int, action: str, user: User = Depends(dep), db: Session = Depends(get_db)):
    if action not in ("pause", "resume", "cancel"):
        raise HTTPException(404, "یافت نشد")
    return V.job_dict(V.job_control(db, V.get_job(db, user.id, job_id), action, user.id))


# ───────────── مقالات ─────────────
def _filters(q, category, decision, has_abstract, needs_review, dup_status, year_from, year_to, min_score, max_score, flag, human):
    return {"q": q, "category": category, "decision": decision, "has_abstract": has_abstract, "needs_review": needs_review,
            "dup_status": dup_status, "year_from": year_from, "year_to": year_to, "min_score": min_score, "max_score": max_score,
            "flag": flag, "human": human}


@router.get("/projects/{project_id}/articles")
def list_articles(project_id: int, page: int = Query(1, ge=1, le=100000), page_size: int = Query(25, ge=1, le=100),
                  sort: str = Query("relevance", pattern="^(relevance|confidence|year|title|id|category)$"),
                  order: str = Query("desc", pattern="^(asc|desc)$"), q: str | None = Query(None, max_length=200),
                  category: str | None = Query(None, max_length=5), decision: str | None = Query(None, max_length=12),
                  has_abstract: bool | None = None, needs_review: bool | None = None,
                  dup_status: str | None = Query(None, pattern="^(none|possible|merged|not_duplicate)$"),
                  year_from: int | None = None, year_to: int | None = None, min_score: float | None = None,
                  max_score: float | None = None, flag: str | None = Query(None, max_length=40), human: bool | None = None,
                  user: User = Depends(dep), db: Session = Depends(get_db)):
    p = _own(db, user, project_id)
    f = _filters(q, category, decision, has_abstract, needs_review, dup_status, year_from, year_to, min_score, max_score, flag, human)
    return V.list_articles(db, p.id, f, sort, order, page, page_size)


@router.get("/projects/{project_id}/review-queue")
def review_queue(project_id: int, kind: str = Query("all", pattern="^(all|uncertain|low_confidence|incomplete_metadata|disagreement|ambiguous_exclusion)$"),
                 page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), user: User = Depends(dep),
                 db: Session = Depends(get_db)):
    p = _own(db, user, project_id)
    f: dict = {"needs_review": True, "human": False}
    if kind == "uncertain":
        f["category"] = "D"
    elif kind != "all":
        f["flag"] = {"disagreement": "signal_disagreement"}.get(kind, kind)
    return V.list_articles(db, p.id, f, "confidence", "asc", page, page_size)


@router.get("/projects/{project_id}/duplicates")
def duplicates(project_id: int, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), user: User = Depends(dep),
               db: Session = Depends(get_db)):
    p = _own(db, user, project_id)
    r = V.list_articles(db, p.id, {"dup_status": "possible"}, "id", "asc", page, page_size)
    ids = [i["duplicate_of_id"] for i in r["items"] if i["duplicate_of_id"]]
    orig = {a.id: V.article_summary(a) for a in db.scalars(select(ScreeningArticle).where(
        ScreeningArticle.project_id == p.id, ScreeningArticle.id.in_(ids)))} if ids else {}
    for i in r["items"]:
        i["original"] = orig.get(i["duplicate_of_id"])
    return r


@router.get("/articles/{article_id}")
def article(article_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    return V.article_detail(db, V.get_article(db, user.id, article_id))


@router.patch("/articles/{article_id}/decision")
def patch_decision(article_id: int, body: DecisionIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    a = V.get_article(db, user.id, article_id)
    V.set_human_decision(db, a, user.id, body.decision, body.reason, body.notes, body.reason_code)
    return V.article_detail(db, a)


@router.post("/projects/{project_id}/articles/bulk-decision")
def bulk_decision(project_id: int, body: BulkIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    p = _own(db, user, project_id)
    rate_limit(f"ss:bulk:{user.id}", 60, 3600)
    arts = db.scalars(select(ScreeningArticle).where(ScreeningArticle.project_id == p.id,
                                                     ScreeningArticle.id.in_(body.article_ids))).all()
    if len(arts) != len(set(body.article_ids)):
        raise HTTPException(404, "برخی مقالات یافت نشدند")
    for a in arts:
        V.set_human_decision(db, a, user.id, body.decision, body.reason, "", body.reason_code)
    return {"updated": len(arts)}


@router.post("/articles/{article_id}/merge")
def merge(article_id: int, body: MergeIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    dup = V.get_article(db, user.id, article_id)
    keep = V.merge_articles(db, user.id, dup, body.into)
    return V.article_detail(db, keep)


@router.post("/articles/{article_id}/not-duplicate")
def not_duplicate(article_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    a = V.get_article(db, user.id, article_id)
    if a.dup_status != "possible":
        raise HTTPException(409, "این رکورد در وضعیت «احتمالی تکراری» نیست")
    a.dup_status = "not_duplicate"
    V.audit_event(db, a.project_id, user.id, "deduplication", {"kind": "not_duplicate", "article_id": a.id})
    db.commit()
    return V.article_summary(a)


# ───────────── آمار / export ─────────────
@router.get("/projects/{project_id}/statistics")
def statistics(project_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    return V.statistics(db, _own(db, user, project_id).id)


@router.post("/projects/{project_id}/exports", status_code=201)
def create_export(project_id: int, body: ExportIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _cfg()
    p = _own(db, user, project_id)
    rate_limit(f"ss:export:{user.id}", 30, 3600)
    flt = {"category": body.category, "decision": body.decision, "needs_review": body.needs_review,
           "include_merged": body.include_merged}
    ex = V.create_export(db, user.id, p, c, body.format, {k: v for k, v in flt.items() if v not in (None, False)})
    return V.export_dict(ex, db.get(ScreeningFile, ex.file_id))


@router.get("/projects/{project_id}/exports")
def list_exports(project_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    p = _own(db, user, project_id)
    return [V.export_dict(e, db.get(ScreeningFile, e.file_id) if e.file_id else None)
            for e in db.scalars(select(ScreeningExport).where(ScreeningExport.project_id == p.id)
                                .order_by(ScreeningExport.id.desc()).limit(100))]


def _own_export(db, user, eid) -> ScreeningExport:
    ex = db.scalar(select(ScreeningExport).where(ScreeningExport.id == eid, ScreeningExport.user_id == user.id))
    if not ex:
        raise HTTPException(404, "خروجی یافت نشد")
    return ex


@router.get("/exports/{export_id}")
def get_export(export_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    ex = _own_export(db, user, export_id)
    return V.export_dict(ex, db.get(ScreeningFile, ex.file_id) if ex.file_id else None)


@router.get("/exports/{export_id}/download")
def download_export(export_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    ex = _own_export(db, user, export_id)
    f, data = V.read_file(db, user.id, ex.file_id or 0)
    ctype = V.EXPORT_FORMATS[ex.format][0]
    return Response(content=data, media_type=ctype, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.filename)}", "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff"})


@router.delete("/exports/{export_id}", status_code=204)
def delete_export(export_id: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    V.delete_export(db, user.id, _own_export(db, user, export_id))
    return Response(status_code=204)
