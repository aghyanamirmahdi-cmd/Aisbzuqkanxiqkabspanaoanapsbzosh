"""Marketplace commerce: real checkout orchestration, order snapshots, auto-publish, delivery info.

Additive only. Every column is added only if it is missing, because a fresh database
gets the current metadata from revision 0001 already.

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def _col(name, typ, default=None, nullable=True):
    return name, sa.Column(name, typ, nullable=nullable, server_default=default)


ADDITIONS = {
    "mp_vendor_profiles": [_col("auto_publish", sa.Boolean(), sa.false(), False)],
    "mp_products": [_col("delivery_info", sa.Text(), "", False)],
    "mp_checkouts": [_col("expires_at", sa.DateTime()), _col("paid_at", sa.DateTime())],
    "mp_vendor_orders": [_col("customer_note", sa.String(500), "", False), _col("paid_at", sa.DateTime())],
    "mp_order_items": [
        _col("store_id", sa.Integer()),
        _col("store_name", sa.String(160), "", False),
        _col("product_type", sa.String(16), "physical", False),
        _col("delivery_info", sa.Text(), "", False),
    ],
    "mp_payments": [_col("provider_txn_ref", sa.String(160), "", False)],
}

INDEXES = [
    ("ix_mp_vendor_orders_paid_at", "mp_vendor_orders", ["paid_at"]),
    ("ix_mp_order_items_store_id", "mp_order_items", ["store_id"]),
    ("ix_mp_payments_provider_ref", "mp_payments", ["provider_ref"]),
]


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    for table, cols in ADDITIONS.items():
        if table not in tables:
            continue
        existing = {c["name"] for c in insp.get_columns(table)}
        for name, column in cols:
            if name not in existing:
                op.add_column(table, column)
    insp = sa.inspect(bind)
    for name, table, cols in INDEXES:
        if table in tables and name not in {i["name"] for i in insp.get_indexes(table)}:
            op.create_index(name, table, cols)


def downgrade():
    # عمداً غیرمخرب: ستون‌های سفارش/پرداخت حذف نمی‌شوند تا داده مالی از بین نرود.
    pass
