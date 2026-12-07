"""Marketplace wallet: ledger + manual card-to-card top-up requests (additive).

Revision ID: 0017
Revises: 0016
"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "mp_wallet_entries" not in existing:
        op.create_table("mp_wallet_entries",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("amount_minor", sa.Integer(), nullable=False),
            sa.Column("entry_type", sa.String(24), nullable=False),
            sa.Column("reference", sa.String(120), nullable=False),
            sa.Column("description", sa.String(300), nullable=False, server_default=""),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("reference", name="uq_mp_wallet_reference"))
        op.create_index("ix_mp_wallet_entries_user_id", "mp_wallet_entries", ["user_id"])
    if "mp_wallet_topups" not in existing:
        op.create_table("mp_wallet_topups",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("amount_minor", sa.Integer(), nullable=False),
            sa.Column("tracking_ref", sa.String(80), nullable=False, server_default=""),
            sa.Column("payer_last4", sa.String(4), nullable=False, server_default=""),
            sa.Column("paid_at_text", sa.String(80), nullable=False, server_default=""),
            sa.Column("note", sa.String(500), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("approved_amount_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("reason", sa.String(500), nullable=False, server_default=""),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False))
        op.create_index("ix_mp_wallet_topups_user_id", "mp_wallet_topups", ["user_id"])
        op.create_index("ix_mp_wallet_topups_status", "mp_wallet_topups", ["status"])


def downgrade():
    pass  # عمداً غیرمخرب: داده مالی حذف نمی‌شود
