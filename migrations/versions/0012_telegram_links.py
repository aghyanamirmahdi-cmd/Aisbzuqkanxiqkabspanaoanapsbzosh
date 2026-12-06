"""Telegram account links + one-time link codes for the bot ↔ site bridge.

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "telegram_links" not in existing:
        op.create_table(
            "telegram_links",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
            sa.Column("username", sa.String(64), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_telegram_links_user_id", "telegram_links", ["user_id"], unique=True)
        op.create_index("ix_telegram_links_telegram_user_id", "telegram_links", ["telegram_user_id"], unique=True)
    if "telegram_link_codes" not in existing:
        op.create_table(
            "telegram_link_codes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_telegram_link_codes_user_id", "telegram_link_codes", ["user_id"])
        op.create_index("ix_telegram_link_codes_expires_at", "telegram_link_codes", ["expires_at"])


def downgrade():
    op.drop_table("telegram_link_codes")
    op.drop_table("telegram_links")
