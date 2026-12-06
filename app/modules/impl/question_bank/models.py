from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, JSON, Float, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column
from app.core.db import Base, utcnow

class QBSubject(Base):
    __tablename__ = 'qb_subjects'
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(Text, default='')
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    demo_batch_id: Mapped[int | None] = mapped_column(ForeignKey('qb_demo_batches.id', ondelete='SET NULL'), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

class QBCategory(Base):
    __tablename__ = 'qb_categories'
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey('qb_subjects.id', ondelete='RESTRICT'), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey('qb_categories.id', ondelete='RESTRICT'), index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(Text, default='')
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    demo_batch_id: Mapped[int | None] = mapped_column(ForeignKey('qb_demo_batches.id', ondelete='SET NULL'), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class QBDifficulty(Base):
    __tablename__ = 'qb_difficulties'
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    weight: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class QBQuestion(Base):
    __tablename__ = 'qb_questions'
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey('qb_subjects.id', ondelete='RESTRICT'), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey('qb_categories.id', ondelete='RESTRICT'), index=True)
    difficulty_id: Mapped[int | None] = mapped_column(ForeignKey('qb_difficulties.id', ondelete='SET NULL'))
    question_type: Mapped[str] = mapped_column(String(30), default='single_choice', index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    image_id: Mapped[str] = mapped_column(String(120), default='')
    explanation: Mapped[str] = mapped_column(Text, default='')
    source: Mapped[str] = mapped_column(String(500), default='')
    answer_key: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(24), default='pending', index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), index=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    revision_of: Mapped[int | None] = mapped_column(ForeignKey('qb_questions.id', ondelete='SET NULL'))
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    fingerprint: Mapped[str] = mapped_column(String(64), default='', index=True)
    demo_batch_id: Mapped[int | None] = mapped_column(ForeignKey('qb_demo_batches.id', ondelete='SET NULL'), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

class QBQuestionOption(Base):
    __tablename__ = 'qb_question_options'
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey('qb_questions.id', ondelete='CASCADE'), index=True)
    body: Mapped[str] = mapped_column(Text, default='')
    image_id: Mapped[str] = mapped_column(String(120), default='')
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

class QBQuestionSubmission(Base):
    __tablename__ = 'qb_question_submissions'
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey('qb_questions.id', ondelete='CASCADE'), index=True)
    submitted_by: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(24), default='pending', index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class QBReviewEvent(Base):
    __tablename__ = 'qb_question_review_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey('qb_questions.id', ondelete='CASCADE'), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    action: Mapped[str] = mapped_column(String(30))
    note: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class QBUserAccess(Base):
    __tablename__ = 'qb_user_access'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    role: Mapped[str] = mapped_column(String(30), default='participant')
    capabilities: Mapped[list] = mapped_column(JSON, default=list)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

class QBUserScope(Base):
    __tablename__ = 'qb_user_scopes'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey('qb_subjects.id', ondelete='CASCADE'))
    category_id: Mapped[int | None] = mapped_column(ForeignKey('qb_categories.id', ondelete='CASCADE'))
    include_descendants: Mapped[bool] = mapped_column(Boolean, default=True)

class QBExam(Base):
    __tablename__ = 'qb_exams'
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    description: Mapped[str] = mapped_column(Text, default='')
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), index=True)
    visibility: Mapped[str] = mapped_column(String(20), default='private')
    demo_batch_id: Mapped[int | None] = mapped_column(ForeignKey('qb_demo_batches.id', ondelete='SET NULL'), index=True)
    status: Mapped[str] = mapped_column(String(20), default='draft', index=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class QBExamVersion(Base):
    __tablename__ = 'qb_exam_versions'
    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey('qb_exams.id', ondelete='CASCADE'), index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint('exam_id','version'),)

class QBExamVersionQuestion(Base):
    __tablename__ = 'qb_exam_version_questions'
    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey('qb_exam_versions.id', ondelete='CASCADE'), index=True)
    question_id: Mapped[int | None] = mapped_column(ForeignKey('qb_questions.id', ondelete='SET NULL'))
    position: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    answer_key: Mapped[dict] = mapped_column(JSON, default=dict)
    points: Mapped[float] = mapped_column(Float, default=1.0)

class QBExamAccess(Base):
    __tablename__ = 'qb_exam_access'
    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey('qb_exams.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)

class QBAttempt(Base):
    __tablename__ = 'qb_exam_attempts'
    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey('qb_exams.id', ondelete='RESTRICT'), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey('qb_exam_versions.id', ondelete='RESTRICT'))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), index=True)
    status: Mapped[str] = mapped_column(String(24), default='in_progress', index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[float | None] = mapped_column(Float)
    max_score: Mapped[float | None] = mapped_column(Float)

class QBAttemptAnswer(Base):
    __tablename__ = 'qb_attempt_answers'
    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey('qb_exam_attempts.id', ondelete='CASCADE'), index=True)
    version_question_id: Mapped[int] = mapped_column(ForeignKey('qb_exam_version_questions.id', ondelete='RESTRICT'))
    answer: Mapped[dict] = mapped_column(JSON, default=dict)
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint('attempt_id','version_question_id'),)

class QBImportBatch(Base):
    __tablename__ = 'qb_import_batches'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    format: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default='preview')
    rows: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class QBDemoBatch(Base):
    __tablename__ = 'qb_demo_batches'
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(120), default='demo')
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class QBActivityLog(Base):
    __tablename__ = 'qb_activity_logs'
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    action: Mapped[str] = mapped_column(String(80), index=True)
    target_type: Mapped[str] = mapped_column(String(40), default='')
    target_id: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

class QBQuestionMedia(Base):
    __tablename__ = 'qb_question_media'
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey('qb_questions.id', ondelete='CASCADE'), index=True)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class QBAttemptGrade(Base):
    __tablename__ = 'qb_attempt_grades'
    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey('qb_exam_attempts.id', ondelete='CASCADE'), index=True)
    grader_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    version_question_id: Mapped[int] = mapped_column(ForeignKey('qb_exam_version_questions.id', ondelete='RESTRICT'))
    score: Mapped[float] = mapped_column(Float, default=0)
    feedback: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint('attempt_id','version_question_id'),)
