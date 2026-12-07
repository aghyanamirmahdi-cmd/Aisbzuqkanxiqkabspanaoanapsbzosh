"""game assets (configurable images for image-based games)

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade():
    # دیتابیس تازه: 0001 با metadata فعلی جدول را ساخته است.
    if "game_assets" in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        "game_assets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("file_key", sa.String(length=200), nullable=False),
        sa.Column("content_type", sa.String(length=40), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("game_id", "slot", name="uq_game_assets_game_slot"),
        sa.CheckConstraint("slot >= 0 AND slot < 64", name="ck_game_assets_slot"),
    )
    op.create_index("ix_game_assets_game_id", "game_assets", ["game_id"], unique=False)


def downgrade():
    op.drop_index("ix_game_assets_game_id", table_name="game_assets")
    op.drop_table("game_assets")
