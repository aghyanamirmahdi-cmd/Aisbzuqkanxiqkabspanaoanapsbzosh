"""مدل‌های SMART SCREEN (SQLAlchemy 2). همهٔ جدول‌ها با پیشوند screening_ و مالکیت از طریق user_id.
FK ها در PostgreSQL ON DELETE CASCADE دارند؛ چون SQLite در پروژه PRAGMA foreign_keys ندارد،
حذف پروژه در service.delete_project به‌صورت صریح و پورتابل فرزندها را هم پاک می‌کند."""
from datetime import datetime

from sqlalchemy import (JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow

JOB_STATUSES = ("queued", "running", "paused", "completed", "failed", "cancelled", "model_unavailable")
ACTIVE_JOB = ("queued", "running", "paused", "model_unavailable")


class ScreeningProject(Base):
    __tablename__ = "screening_projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active")
    settings: Mapped[dict] = mapped_column(JSON, default=dict)     # backend, thresholds, weights, batch_size, ...
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ScreeningProtocol(Base):
    __tablename__ = "screening_protocols"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_ss_protocol_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    protocol_json: Mapped[dict] = mapped_column(JSON, default=dict)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreeningImport(Base):
    __tablename__ = "screening_imports"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # screening_files.id (بدون FK حلقوی)
    filename: Mapped[str] = mapped_column(String(255))
    format: Mapped[str] = mapped_column(String(20), default="")
    status: Mapped[str] = mapped_column(String(20), default="queued")      # queued|processing|completed|failed
    total_records: Mapped[int] = mapped_column(Integer, default=0)
    processed_records: Mapped[int] = mapped_column(Integer, default=0)    # cursor برای ادامهٔ پس از restart
    imported_records: Mapped[int] = mapped_column(Integer, default=0)
    failed_records: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_records: Mapped[int] = mapped_column(Integer, default=0)    # تکراری قطعی (ادغام‌شده در رکورد موجود)
    possible_duplicate_records: Mapped[int] = mapped_column(Integer, default=0)
    error_summary: Mapped[list] = mapped_column(JSON, default=list)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    preview: Mapped[list] = mapped_column(JSON, default=list)
    encoding: Mapped[str] = mapped_column(String(20), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ScreeningJob(Base):
    __tablename__ = "screening_jobs"
    __table_args__ = (Index("ix_ss_jobs_status_created", "status", "created_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_type: Mapped[str] = mapped_column(String(20))                    # import | screen
    status: Mapped[str] = mapped_column(String(20), default="queued")
    params: Mapped[dict] = mapped_column(JSON, default=dict)             # snapshot وزن‌ها/آستانه‌ها/backend/نسخه پروتکل
    import_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    progress_done: Mapped[int] = mapped_column(Integer, default=0)
    progress_failed: Mapped[int] = mapped_column(Integer, default=0)
    progress_percent: Mapped[float] = mapped_column(Float, default=0.0)
    cursor_id: Mapped[int] = mapped_column(Integer, default=0)           # آخرین article.id پردازش‌شده
    current_stage: Mapped[str] = mapped_column(String(40), default="queued")
    error_summary: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    worker_id: Mapped[str] = mapped_column(String(64), default="")
    run_info: Mapped[dict] = mapped_column(JSON, default=dict)           # مدل/نسخه/روش/زمان‌ها
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreeningArticle(Base):
    __tablename__ = "screening_articles"
    # شناسه‌ها nullable‌اند؛ در PostgreSQL و SQLite چند NULL در UNIQUE مجاز است
    __table_args__ = (
        UniqueConstraint("project_id", "doi", name="uq_ss_article_doi"),
        UniqueConstraint("project_id", "pmid", name="uq_ss_article_pmid"),
        UniqueConstraint("project_id", "pmcid", name="uq_ss_article_pmcid"),
        Index("ix_ss_article_rank", "project_id", "relevance_score"),
        Index("ix_ss_article_final", "project_id", "final_decision", "category"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    import_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    record_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pmid: Mapped[str | None] = mapped_column(String(20), nullable=True)
    pmcid: Mapped[str | None] = mapped_column(String(20), nullable=True)
    title: Mapped[str] = mapped_column(Text, default="")
    abstract: Mapped[str] = mapped_column(Text, default="")
    authors: Mapped[list] = mapped_column(JSON, default=list)
    journal: Mapped[str] = mapped_column(String(500), default="")
    publication_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    publication_date: Mapped[str] = mapped_column(String(60), default="")
    url: Mapped[str] = mapped_column(String(1000), default="")
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    publication_type: Mapped[list] = mapped_column(JSON, default=list)
    language: Mapped[str] = mapped_column(String(20), default="")
    volume: Mapped[str] = mapped_column(String(50), default="")
    issue: Mapped[str] = mapped_column(String(50), default="")
    pages: Mapped[str] = mapped_column(String(50), default="")
    affiliations: Mapped[list] = mapped_column(JSON, default=list)
    source_database: Mapped[str] = mapped_column(String(60), default="")
    raw_record: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    external_info: Mapped[dict] = mapped_column(JSON, default=dict)    # فیلدهای تکمیل‌شده از منابع خارجی + منبع/زمان
    sources: Mapped[list] = mapped_column(JSON, default=list)          # فایل‌ها/رکوردهای ادغام‌شده
    metadata_completeness: Mapped[float] = mapped_column(Float, default=0.0)
    has_abstract: Mapped[bool] = mapped_column(Boolean, default=False)
    dup_status: Mapped[str] = mapped_column(String(14), default="none", index=True)   # none|possible|merged|not_duplicate
    duplicate_of_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dup_similarity: Mapped[float | None] = mapped_column(Float, nullable=True)
    # نتیجهٔ جاری غربالگری (denormalized برای فهرست/مرتب‌سازی سریع)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    category: Mapped[str | None] = mapped_column(String(1), nullable=True)
    ai_decision: Mapped[str | None] = mapped_column(String(12), nullable=True)
    human_decision: Mapped[str | None] = mapped_column(String(12), nullable=True)
    final_decision: Mapped[str | None] = mapped_column(String(12), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    rationale: Mapped[str] = mapped_column(Text, default="")
    review_flags: Mapped[list] = mapped_column(JSON, default=list)
    flags_text: Mapped[str] = mapped_column(String(300), default="")    # «|flag|flag|» برای فیلتر پورتابل
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    screened_protocol_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    screened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ScreeningDecision(Base):
    __tablename__ = "screening_decisions"
    __table_args__ = (UniqueConstraint("article_id", "stage", "job_id", name="uq_ss_decision_run"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("screening_articles.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    protocol_version: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(20), default="title_abstract")
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    semantic_similarity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    lexical_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    criteria_match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_score_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    category: Mapped[str] = mapped_column(String(1))
    decision: Mapped[str] = mapped_column(String(12))
    reason_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    rationale: Mapped[str] = mapped_column(Text, default="")
    evidence_json: Mapped[dict] = mapped_column(JSON, default=dict)
    missing_fields_json: Mapped[list] = mapped_column(JSON, default=list)
    review_flags: Mapped[list] = mapped_column(JSON, default=list)
    method: Mapped[str] = mapped_column(String(30), default="")        # e5_local|specter2_local|lexical_only|lexical_fallback
    model_id: Mapped[str] = mapped_column(String(200), default="")
    model_version: Mapped[str] = mapped_column(String(100), default="")
    algorithm_version: Mapped[str] = mapped_column(String(30), default="")
    inference_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreeningReviewAction(Base):
    __tablename__ = "screening_review_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("screening_articles.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    previous_decision: Mapped[str | None] = mapped_column(String(12), nullable=True)
    new_decision: Mapped[str | None] = mapped_column(String(12), nullable=True)
    previous_category: Mapped[str | None] = mapped_column(String(1), nullable=True)
    reason: Mapped[str] = mapped_column(String(300), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreeningFile(Base):
    __tablename__ = "screening_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_type: Mapped[str] = mapped_column(String(20))                   # import | export | pdf (فاز ۲)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    checksum: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(20), default="stored")
    linked_article_id: Mapped[int | None] = mapped_column(ForeignKey("screening_articles.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreeningExport(Base):
    __tablename__ = "screening_exports"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    format: Mapped[str] = mapped_column(String(10))
    scope: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="ready")
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreeningEmbedding(Base):
    """cache embedding (بردار float32 فشرده). اندیس‌گذاری با cache_key؛ بدون query سنگین روی JSON."""
    __tablename__ = "screening_embeddings"
    __table_args__ = (UniqueConstraint("project_id", "model_id", "cache_key", name="uq_ss_embedding"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("screening_projects.id", ondelete="CASCADE"), index=True)
    article_id: Mapped[int | None] = mapped_column(ForeignKey("screening_articles.id", ondelete="CASCADE"), nullable=True, index=True)
    scope: Mapped[str] = mapped_column(String(10), default="article")  # article | query
    model_id: Mapped[str] = mapped_column(String(200))
    model_version: Mapped[str] = mapped_column(String(100), default="")
    cache_key: Mapped[str] = mapped_column(String(100))
    content_hash: Mapped[str] = mapped_column(String(64))
    dim: Mapped[int] = mapped_column(Integer)
    vector_data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreeningAuditEvent(Base):
    __tablename__ = "screening_audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("screening_projects.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreeningWorker(Base):
    __tablename__ = "screening_workers"
    worker_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mode: Mapped[str] = mapped_column(String(12), default="standalone")   # standalone | embedded
    backend: Mapped[str] = mapped_column(String(20), default="")
    model_id: Mapped[str] = mapped_column(String(200), default="")
    model_version: Mapped[str] = mapped_column(String(100), default="")
    model_loaded: Mapped[bool] = mapped_column(Boolean, default=False)
    hostname: Mapped[str] = mapped_column(String(120), default="")
    last_error: Mapped[str] = mapped_column(Text, default="")
    jobs_done: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_heartbeat: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_job_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


TABLES = (ScreeningProject, ScreeningProtocol, ScreeningImport, ScreeningJob, ScreeningArticle, ScreeningDecision,
          ScreeningReviewAction, ScreeningFile, ScreeningExport, ScreeningEmbedding, ScreeningAuditEvent, ScreeningWorker)
