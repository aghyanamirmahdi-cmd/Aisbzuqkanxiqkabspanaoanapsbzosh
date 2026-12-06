"""add modular gaming center tables

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


GAME_TABLES = {"game_categories", "games", "game_access_grants", "game_sessions", "game_statistics", "game_favorites"}


def upgrade():
    # دیتابیس تازه: 0001 با metadata فعلی همهٔ جدول‌ها را ساخته است؛ در این حالت چیزی برای افزودن نیست.
    if GAME_TABLES <= set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        "game_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("slug", name="uq_game_categories_slug"),
    )
    op.create_index("ix_game_categories_slug", "game_categories", ["slug"], unique=False)

    op.create_table(
        "games",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=140), nullable=False),
        sa.Column("description", sa.String(length=1200), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("game_categories.id", ondelete="SET NULL")),
        sa.Column("thumbnail_url", sa.String(length=500), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("entry_point", sa.String(length=80), nullable=False),
        sa.Column("supported_devices", sa.JSON(), nullable=False),
        sa.Column("publication_status", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("availability_mode", sa.String(length=16), nullable=False),
        sa.Column("package_type", sa.String(length=16), nullable=False),
        sa.Column("package_key", sa.String(length=500), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("score_direction", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("slug", name="uq_games_slug"),
        sa.CheckConstraint("publication_status IN ('draft','published','archived')", name="ck_games_publication_status"),
        sa.CheckConstraint("availability_mode IN ('all','selected')", name="ck_games_availability_mode"),
        sa.CheckConstraint("package_type IN ('builtin','packaged')", name="ck_games_package_type"),
        sa.CheckConstraint("score_direction IN ('higher','lower')", name="ck_games_score_direction"),
    )
    op.create_index("ix_games_slug", "games", ["slug"], unique=False)
    op.create_index("ix_games_category_id", "games", ["category_id"], unique=False)
    op.create_index("ix_games_visible_order", "games", ["publication_status", "is_active", "display_order"], unique=False)

    op.create_table(
        "game_access_grants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False),
        sa.Column("granted_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("granted_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime()),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("game_id", "user_id", name="uq_game_access_game_user"),
    )
    op.create_index("ix_game_access_grants_user_id", "game_access_grants", ["user_id"], unique=False)
    op.create_index("ix_game_access_grants_game_id", "game_access_grants", ["game_id"], unique=False)
    op.create_index("ix_game_access_user_active", "game_access_grants", ["user_id", "is_active"], unique=False)

    op.create_table(
        "game_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("game_version", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime()),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("score", sa.Integer()),
        sa.Column("result", sa.String(length=40), nullable=False),
        sa.Column("challenge_ready_at", sa.DateTime()),
        sa.Column("paused_at", sa.DateTime()),
        sa.Column("paused_total_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("status IN ('started','paused','finished','abandoned')", name="ck_game_sessions_status"),
    )
    op.create_index("ix_game_sessions_user_id", "game_sessions", ["user_id"], unique=False)
    op.create_index("ix_game_sessions_game_id", "game_sessions", ["game_id"], unique=False)
    op.create_index("ix_game_sessions_user_started", "game_sessions", ["user_id", "started_at"], unique=False)
    op.create_index("ix_game_sessions_game_finished", "game_sessions", ["game_id", "finished_at"], unique=False)

    op.create_table(
        "game_statistics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False),
        sa.Column("total_sessions", sa.Integer(), nullable=False),
        sa.Column("total_duration_seconds", sa.Integer(), nullable=False),
        sa.Column("best_score", sa.Integer()),
        sa.Column("last_played_at", sa.DateTime()),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "game_id", name="uq_game_statistics_user_game"),
    )
    op.create_index("ix_game_statistics_user_id", "game_statistics", ["user_id"], unique=False)
    op.create_index("ix_game_statistics_game_id", "game_statistics", ["game_id"], unique=False)

    op.create_table(
        "game_favorites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "game_id", name="uq_game_favorites_user_game"),
    )
    op.create_index("ix_game_favorites_user_id", "game_favorites", ["user_id"], unique=False)
    op.create_index("ix_game_favorites_game_id", "game_favorites", ["game_id"], unique=False)


def downgrade():
    op.drop_table("game_favorites")
    op.drop_table("game_statistics")
    op.drop_table("game_sessions")
    op.drop_table("game_access_grants")
    op.drop_table("games")
    op.drop_table("game_categories")
