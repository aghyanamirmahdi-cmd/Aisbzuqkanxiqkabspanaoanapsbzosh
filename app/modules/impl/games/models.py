from datetime import datetime
from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index,
                        Integer, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column
from app.core.db import Base, utcnow


class GameCategory(Base):
    __tablename__ = "game_categories"
    __table_args__ = (UniqueConstraint("slug", name="uq_game_categories_slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Game(Base):
    __tablename__ = "games"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_games_slug"),
        CheckConstraint("publication_status IN ('draft','published','archived')", name="ck_games_publication_status"),
        CheckConstraint("availability_mode IN ('all','selected')", name="ck_games_availability_mode"),
        CheckConstraint("package_type IN ('builtin','packaged')", name="ck_games_package_type"),
        CheckConstraint("score_direction IN ('higher','lower')", name="ck_games_score_direction"),
        Index("ix_games_visible_order", "publication_status", "is_active", "display_order"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    description: Mapped[str] = mapped_column(String(1200), default="", nullable=False)
    instructions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("game_categories.id", ondelete="SET NULL"), index=True)
    thumbnail_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    version: Mapped[str] = mapped_column(String(40), default="1.0.0", nullable=False)
    entry_point: Mapped[str] = mapped_column(String(80), default="reaction", nullable=False)
    supported_devices: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    publication_status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    availability_mode: Mapped[str] = mapped_column(String(16), default="selected", nullable=False)
    package_type: Mapped[str] = mapped_column(String(16), default="builtin", nullable=False)
    package_key: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    score_direction: Mapped[str] = mapped_column(String(8), default="higher", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GameAccessGrant(Base):
    __tablename__ = "game_access_grants"
    __table_args__ = (
        UniqueConstraint("game_id", "user_id", name="uq_game_access_game_user"),
        Index("ix_game_access_user_active", "user_id", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), nullable=False, index=True)
    granted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class GameSession(Base):
    __tablename__ = "game_sessions"
    __table_args__ = (
        CheckConstraint("status IN ('started','paused','finished','abandoned')", name="ck_game_sessions_status"),
        Index("ix_game_sessions_user_started", "user_id", "started_at"),
        Index("ix_game_sessions_game_finished", "game_id", "finished_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="RESTRICT"), nullable=False, index=True)
    game_version: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="started", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)
    result: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    challenge_ready_at: Mapped[datetime | None] = mapped_column(DateTime)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime)
    paused_total_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class GameStatistics(Base):
    __tablename__ = "game_statistics"
    __table_args__ = (UniqueConstraint("user_id", "game_id", name="uq_game_statistics_user_game"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), nullable=False, index=True)
    total_sessions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    best_score: Mapped[int | None] = mapped_column(Integer)
    last_played_at: Mapped[datetime | None] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GameFavorite(Base):
    __tablename__ = "game_favorites"
    __table_args__ = (UniqueConstraint("user_id", "game_id", name="uq_game_favorites_user_game"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class GameAsset(Base):
    """تصویر قابل‌پیکربندی یک بازی (مثلاً ۸ تصویر بازی حافظهٔ تصویری). بایت‌ها در storage مشترک پروژه ذخیره می‌شوند."""
    __tablename__ = "game_assets"
    __table_args__ = (
        UniqueConstraint("game_id", "slot", name="uq_game_assets_game_slot"),
        CheckConstraint("slot >= 0 AND slot < 64", name="ck_game_assets_slot"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), nullable=False, index=True)
    slot: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    file_key: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(40), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
