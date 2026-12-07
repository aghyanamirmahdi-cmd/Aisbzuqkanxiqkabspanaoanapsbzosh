"""StudySpace — مدل‌های دیتابیس (جدول‌های ss_*). همه‌ی داده‌ها در دیتابیس اصلی پلتفرم‌اند.
ستون is_test: داده‌ی آزمایشی «سلامت سامانه» که جدا از داده‌ی واقعی پاک می‌شود."""
from datetime import datetime
from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column
from app.core.db import Base, utcnow

PUBLIC, PRIVATE, UNLISTED = "public", "private", "unlisted"
VISIBILITIES = (PUBLIC, PRIVATE, UNLISTED)
R_OWNER, R_ADMIN, R_MOD, R_MEMBER = "owner", "admin", "moderator", "member"
ROLES = (R_OWNER, R_ADMIN, R_MOD, R_MEMBER)
M_ACTIVE, M_PENDING, M_LEFT, M_KICKED, M_BANNED = "active", "pending", "left", "kicked", "banned"


def _fk_user(null=False):
    return mapped_column(ForeignKey("users.id", ondelete="SET NULL" if null else "CASCADE"), index=True, nullable=null)


class SSRoom(Base):
    __tablename__ = "ss_rooms"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = _fk_user()
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(60), default="general", index=True)
    cover_file_id: Mapped[int | None] = mapped_column(ForeignKey("files.id", ondelete="SET NULL"))
    cover_v: Mapped[int | None] = mapped_column(Integer)           # نسخه‌ی تصویر کاور (None = بدون کاور)؛ بلاب: ss/cover/{id}
    visibility: Mapped[str] = mapped_column(String(10), default=PRIVATE, index=True)
    join_policy: Mapped[str] = mapped_column(String(10), default="open")  # open | request
    max_members: Mapped[int] = mapped_column(Integer, default=10)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    allow_chat: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_upload: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_invite: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_share_page: Mapped[bool] = mapped_column(Boolean, default=True)
    timer_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    book_id: Mapped[int | None] = mapped_column(Integer)          # ss_files.id کتاب فعلی
    host_page: Mapped[int] = mapped_column(Integer, default=1)     # صفحه‌ی مرجع میزبان
    group_on: Mapped[bool] = mapped_column(Boolean, default=False)  # پیشنهاد مطالعه‌ی گروهی
    status: Mapped[str] = mapped_column(String(12), default="active", index=True)  # active|closed|disabled
    v: Mapped[int] = mapped_column(Integer, default=1)             # نسخه‌ی وضعیت مشترک
    is_test: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_active_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)


class SSMember(Base):
    __tablename__ = "ss_members"
    __table_args__ = (UniqueConstraint("room_id", "user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("ss_rooms.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = _fk_user()
    role: Mapped[str] = mapped_column(String(10), default=R_MEMBER)
    status: Mapped[str] = mapped_column(String(10), default=M_ACTIVE, index=True)
    perms: Mapped[dict] = mapped_column(JSON, default=dict)        # مجوزهای تعیین‌شده‌ی مالک برای مدیر
    page: Mapped[int] = mapped_column(Integer, default=1)
    following: Mapped[bool] = mapped_column(Boolean, default=False)
    share_page: Mapped[bool] = mapped_column(Boolean, default=False)  # رضایت به نمایش صفحه‌ی خود
    state: Mapped[str] = mapped_column(String(10), default="away")   # reading|break|away
    file_id: Mapped[int | None] = mapped_column(Integer)             # کتابی که الان باز کرده (فقط اگر کتاب اتاق باشد)
    timer_joined: Mapped[bool] = mapped_column(Boolean, default=False)  # عضو جلسه‌ی تمرکز گروهی شده
    share_live: Mapped[bool] = mapped_column(Boolean, default=False)    # رضایت به «نگاه زنده» به تست HTML (پیش‌فرض خاموش)
    watch_uid: Mapped[int | None] = mapped_column(Integer)           # کاربری که الان تماشایش می‌کنم
    watch_at: Mapped[datetime | None] = mapped_column(DateTime)
    session_started_at: Mapped[datetime | None] = mapped_column(DateTime)   # شروع جلسه‌ی مطالعه‌ی باز
    session_from_page: Mapped[int | None] = mapped_column(Integer)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SSInvite(Base):
    __tablename__ = "ss_invites"
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("ss_rooms.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256؛ توکن خام ذخیره نمی‌شود
    role: Mapped[str] = mapped_column(String(10), default=R_MEMBER)
    max_uses: Mapped[int | None] = mapped_column(Integer)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int | None] = _fk_user(True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SSMessage(Base):
    __tablename__ = "ss_messages"
    __table_args__ = (Index("ix_ss_msg_room_id", "room_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("ss_rooms.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = _fk_user(True)
    body: Mapped[str] = mapped_column(Text)
    reply_to: Mapped[int | None] = mapped_column(Integer)
    system: Mapped[bool] = mapped_column(Boolean, default=False)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SSReport(Base):
    __tablename__ = "ss_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("ss_rooms.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[int | None] = mapped_column(Integer)
    reporter_id: Mapped[int | None] = _fk_user(True)
    reason: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SSFile(Base):
    """کتابخانه‌ی StudySpace؛ محتوا از طریق Storage Adapter پلتفرم (کلید ss/...) ذخیره می‌شود."""
    __tablename__ = "ss_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = _fk_user()
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(8))                    # pdf | html
    category: Mapped[str] = mapped_column(String(60), default="general", index=True)
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    access: Mapped[str] = mapped_column(String(8), default="private")  # private | room | public
    status: Mapped[str] = mapped_column(String(10), default="active")  # active|pending|rejected|deleted
    allow_download: Mapped[bool] = mapped_column(Boolean, default=False)  # دانلود فقط با اجازه‌ی مالک
    is_test: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SSRoomFile(Base):
    __tablename__ = "ss_room_files"
    __table_args__ = (UniqueConstraint("room_id", "file_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("ss_rooms.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("ss_files.id", ondelete="CASCADE"), index=True)
    added_by: Mapped[int | None] = _fk_user(True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SSTimer(Base):
    """زمان‌سنج گروهی: همه‌ی زمان‌ها به ساعت سرور (UTC)؛ مرورگر فقط نمایش می‌دهد."""
    __tablename__ = "ss_timers"
    room_id: Mapped[int] = mapped_column(ForeignKey("ss_rooms.id", ondelete="CASCADE"), primary_key=True)
    phase: Mapped[str] = mapped_column(String(8), default="idle")   # idle|focus|short|long|done
    phase_started_at: Mapped[datetime | None] = mapped_column(DateTime)
    phase_seconds: Mapped[int] = mapped_column(Integer, default=0)
    paused_left: Mapped[int | None] = mapped_column(Integer)
    focus_s: Mapped[int] = mapped_column(Integer, default=1500)
    short_s: Mapped[int] = mapped_column(Integer, default=300)
    long_s: Mapped[int] = mapped_column(Integer, default=900)
    cycles: Mapped[int] = mapped_column(Integer, default=4)
    cycle_no: Mapped[int] = mapped_column(Integer, default=1)


class SSStudyLog(Base):
    __tablename__ = "ss_study_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _fk_user()
    room_id: Mapped[int | None] = mapped_column(ForeignKey("ss_rooms.id", ondelete="SET NULL"), index=True)
    file_id: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime] = mapped_column(DateTime)
    minutes: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(10), default="room")   # room (حضور فعال) | personal (تایمر شخصی)
    page_from: Mapped[int | None] = mapped_column(Integer)
    page_to: Mapped[int | None] = mapped_column(Integer)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class SSEvent(Base):
    """صف رویداد برای ارتباط زنده (polling با cursor). فقط شناسه/نوع؛ هیچ داده‌ی حساسی داخل payload نمی‌رود."""
    __tablename__ = "ss_events"
    __table_args__ = (Index("ix_ss_ev_room_id", "room_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("ss_rooms.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SSUserLimit(Base):
    """محدودیت‌های ادمین برای هر کاربر در این ماژول."""
    __tablename__ = "ss_user_limits"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    can_create: Mapped[bool] = mapped_column(Boolean, default=True)
    can_upload: Mapped[bool] = mapped_column(Boolean, default=True)
    banned: Mapped[bool] = mapped_column(Boolean, default=False)
    upload_quota_mb: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(300), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class SSSavedRoom(Base):
    __tablename__ = "ss_saved_rooms"
    __table_args__ = (UniqueConstraint("user_id", "room_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _fk_user()
    room_id: Mapped[int] = mapped_column(ForeignKey("ss_rooms.id", ondelete="CASCADE"), index=True)


class SSPersonalTimer(Base):
    """تایمر شخصی پومودورو؛ مثل تایمر گروهی روی ساعت سرور حساب می‌شود."""
    __tablename__ = "ss_personal_timers"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    phase: Mapped[str] = mapped_column(String(8), default="idle")
    phase_started_at: Mapped[datetime | None] = mapped_column(DateTime)
    phase_seconds: Mapped[int] = mapped_column(Integer, default=0)
    paused_left: Mapped[int | None] = mapped_column(Integer)
    focus_s: Mapped[int] = mapped_column(Integer, default=1500)
    short_s: Mapped[int] = mapped_column(Integer, default=300)
    long_s: Mapped[int] = mapped_column(Integer, default=900)
    cycles: Mapped[int] = mapped_column(Integer, default=4)
    cycle_no: Mapped[int] = mapped_column(Integer, default=1)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class SSTestResult(Base):
    """نتیجه‌ی تست HTML تعاملی؛ کاربر فقط از نشست، درصد و زمان را سرور می‌سازد."""
    __tablename__ = "ss_test_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _fk_user()
    room_id: Mapped[int | None] = mapped_column(ForeignKey("ss_rooms.id", ondelete="SET NULL"), index=True)
    file_id: Mapped[int | None] = mapped_column(Integer)
    correct: Mapped[int] = mapped_column(Integer)
    total: Mapped[int] = mapped_column(Integer)
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


# ترتیب وابستگی FK (برای migration)
TABLES = (SSRoom, SSMember, SSInvite, SSMessage, SSReport, SSFile, SSRoomFile, SSTimer,
          SSStudyLog, SSEvent, SSUserLimit, SSSavedRoom, SSPersonalTimer, SSTestResult)
