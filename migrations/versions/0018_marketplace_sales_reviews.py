"""Marketplace: timed discounts (flash sale) + product reviews/ratings (additive, idempotent).

یک دیتابیس تازه metadata فعلی را از revision 0001 می‌گیرد؛ پس هر ستون/جدول/ایندکس فقط در صورت نبودن ساخته می‌شود.

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

PRODUCT_COLS = [
    ("sale_discount_minor", sa.Column("sale_discount_minor", sa.Integer(), nullable=False, server_default="0")),
    ("sale_starts_at", sa.Column("sale_starts_at", sa.DateTime(), nullable=True)),
    ("sale_ends_at", sa.Column("sale_ends_at", sa.DateTime(), nullable=True)),
    ("rating_count", sa.Column("rating_count", sa.Integer(), nullable=False, server_default="0")),
    ("rating_sum", sa.Column("rating_sum", sa.Integer(), nullable=False, server_default="0")),
]


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "mp_products" in tables:
        existing = {c["name"] for c in insp.get_columns("mp_products")}
        for name, col in PRODUCT_COLS:
            if name not in existing:
                op.add_column("mp_products", col)
        insp = sa.inspect(bind)
        if "ix_mp_products_sale_ends_at" not in {i["name"] for i in insp.get_indexes("mp_products")}:
            op.create_index("ix_mp_products_sale_ends_at", "mp_products", ["sale_ends_at"])

    if "mp_product_reviews" not in tables:
        op.create_table(
            "mp_product_reviews",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("product_id", sa.Integer(), sa.ForeignKey("mp_products.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("order_id", sa.Integer(), sa.ForeignKey("mp_vendor_orders.id", ondelete="SET NULL"), nullable=True),
            sa.Column("rating", sa.Integer(), nullable=False),
            sa.Column("body", sa.String(2000), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="published"),
            sa.Column("moderation_reason", sa.String(300), nullable=False, server_default=""),
            sa.Column("vendor_reply", sa.String(1000), nullable=False, server_default=""),
            sa.Column("vendor_replied_at", sa.DateTime(), nullable=True),
            sa.Column("vendor_replied_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("product_id", "user_id", name="uq_mp_review_product_user"),
            sa.CheckConstraint("rating >= 1 AND rating <= 5", name="ck_mp_review_rating"),
        )
        op.create_index("ix_mp_product_reviews_product_id", "mp_product_reviews", ["product_id"])
        op.create_index("ix_mp_product_reviews_user_id", "mp_product_reviews", ["user_id"])
        op.create_index("ix_mp_product_reviews_status", "mp_product_reviews", ["status"])
        op.create_index("ix_mp_review_product_status", "mp_product_reviews", ["product_id", "status"])


def downgrade():
    # عمداً غیرمخرب: نظرات و ستون‌های قیمت حذف نمی‌شوند تا داده از بین نرود.
    pass
