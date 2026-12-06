"""Marketplace tables (additive only; existing tables/data are untouched).

The schema is written out explicitly (not derived from the live models), so this
revision always produces the same tables on SQLite and PostgreSQL. Later model
changes must go into new revisions.

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

TABLES = [
    "mp_vendor_profiles", "mp_store_categories", "mp_stores", "mp_product_categories",
    "mp_products", "mp_product_images", "mp_uploaded_images", "mp_carts", "mp_cart_items",
    "mp_checkouts", "mp_vendor_orders", "mp_order_items", "mp_payments", "mp_payment_events",
    "mp_ledger_entries", "mp_commission_rules", "mp_payout_profiles", "mp_payout_requests",
    "mp_refunds", "mp_shipping_records",
]


def _id():
    return sa.Column("id", sa.Integer(), primary_key=True)


def _fk(col, target, ondelete, nullable=False):
    return sa.Column(col, sa.Integer(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _s(name, n, default=None, nullable=False):
    return sa.Column(name, sa.String(n), nullable=nullable)


def _ts(name, nullable=False):
    return sa.Column(name, sa.DateTime(), nullable=nullable)


def _i(name, nullable=False):
    return sa.Column(name, sa.Integer(), nullable=nullable)


def _b(name):
    return sa.Column(name, sa.Boolean(), nullable=False)


def _ix(table, *cols, unique=False, name=None):
    op.create_index(name or f"ix_{table}_{cols[0]}", table, list(cols), unique=unique)


def upgrade():
    # دیتابیس تازه: 0001 با metadata فعلی همهٔ جدول‌ها را ساخته است؛ در این حالت چیزی برای افزودن نیست.
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if set(TABLES) <= existing:
        return
    t = "mp_vendor_profiles"
    op.create_table(t, _id(), _fk("user_id", "users.id", "CASCADE"), _s("status", 24), _s("application_note", 1000),
                    _b("can_create_store"), _b("can_publish_products"), _b("can_manage_orders"),
                    _b("can_view_finances"), _b("can_request_payout"), _i("max_stores"), _i("product_publish_limit"),
                    _fk("reviewed_by", "users.id", "SET NULL", True), _ts("reviewed_at", True), _ts("created_at"))
    _ix(t, "user_id", unique=True); _ix(t, "status")

    for t in ("mp_store_categories", "mp_product_categories"):
        op.create_table(t, _id(), _s("name", 100), _s("slug", 120), _b("is_active"), sa.UniqueConstraint("name"))
        _ix(t, "slug", unique=True)

    t = "mp_stores"
    op.create_table(t, _id(), _fk("vendor_id", "users.id", "RESTRICT"),
                    _fk("category_id", "mp_store_categories.id", "SET NULL", True),
                    _s("name", 160), _s("slug", 180), _s("logo_key", 500), _s("cover_key", 500),
                    _s("short_description", 500), sa.Column("description", sa.Text(), nullable=False),
                    _s("contact_email", 255), _s("contact_phone", 40), _s("country", 80), _s("city", 100),
                    _s("address", 500), sa.Column("policies", sa.JSON(), nullable=False),
                    _s("status", 24), _s("verification_status", 24), _b("is_public"), _b("is_featured"),
                    _s("rejection_reason", 500), _ts("created_at"), _ts("updated_at"))
    _ix(t, "vendor_id"); _ix(t, "slug", unique=True); _ix(t, "status")
    _ix(t, "status", "is_public", name="ix_mp_store_public")

    t = "mp_products"
    op.create_table(t, _id(), _fk("store_id", "mp_stores.id", "CASCADE"),
                    _fk("category_id", "mp_product_categories.id", "SET NULL", True),
                    _s("name", 180), _s("slug", 200), _s("short_description", 500),
                    sa.Column("description", sa.Text(), nullable=False), _s("main_image_key", 500),
                    _i("price_minor"), _i("discount_minor"), _s("currency", 8), _i("stock_qty"), _s("sku", 80),
                    _s("product_type", 16), _s("status", 24), _b("is_featured"), _ts("created_at"), _ts("updated_at"),
                    sa.UniqueConstraint("store_id", "slug", name="uq_mp_product_store_slug"),
                    sa.CheckConstraint("price_minor >= 0", name="ck_mp_product_price_nonnegative"),
                    sa.CheckConstraint("discount_minor >= 0 AND discount_minor <= price_minor", name="ck_mp_product_discount_valid"),
                    sa.CheckConstraint("stock_qty >= 0", name="ck_mp_product_stock_nonnegative"))
    _ix(t, "store_id"); _ix(t, "slug"); _ix(t, "status")
    _ix(t, "status", "store_id", name="ix_mp_product_public")

    t = "mp_product_images"
    op.create_table(t, _id(), _fk("product_id", "mp_products.id", "CASCADE"), _s("file_key", 500), _i("sort_order"))
    _ix(t, "product_id")

    t = "mp_uploaded_images"
    op.create_table(t, _id(), _fk("store_id", "mp_stores.id", "CASCADE"), _fk("vendor_id", "users.id", "CASCADE"),
                    _s("file_key", 500), _ts("created_at"), sa.UniqueConstraint("file_key"))
    _ix(t, "store_id"); _ix(t, "vendor_id")

    t = "mp_carts"
    op.create_table(t, _id(), _fk("user_id", "users.id", "CASCADE"), _ts("updated_at"))
    _ix(t, "user_id", unique=True)

    t = "mp_cart_items"
    op.create_table(t, _id(), _fk("cart_id", "mp_carts.id", "CASCADE"), _fk("product_id", "mp_products.id", "CASCADE"),
                    _i("quantity"), sa.UniqueConstraint("cart_id", "product_id"),
                    sa.CheckConstraint("quantity > 0", name="ck_mp_cart_qty_positive"))
    _ix(t, "cart_id"); _ix(t, "product_id")

    t = "mp_checkouts"
    op.create_table(t, _id(), _s("public_id", 40), _fk("customer_id", "users.id", "RESTRICT"), _i("amount_minor"),
                    _s("currency", 8), _s("status", 24), _s("payment_provider", 32), _s("provider_ref", 160), _ts("created_at"))
    _ix(t, "public_id", unique=True); _ix(t, "customer_id"); _ix(t, "status")

    t = "mp_vendor_orders"
    op.create_table(t, _id(), _s("order_number", 40), _fk("checkout_id", "mp_checkouts.id", "RESTRICT"),
                    _fk("vendor_id", "users.id", "RESTRICT"), _fk("customer_id", "users.id", "RESTRICT"),
                    _i("total_minor"), _s("currency", 8), _s("payment_status", 20), _s("status", 24),
                    sa.Column("shipping_snapshot", sa.JSON(), nullable=False), _ts("created_at"))
    _ix(t, "order_number", unique=True); _ix(t, "checkout_id"); _ix(t, "vendor_id"); _ix(t, "customer_id"); _ix(t, "status")

    t = "mp_order_items"
    op.create_table(t, _id(), _fk("order_id", "mp_vendor_orders.id", "RESTRICT"), _fk("product_id", "mp_products.id", "RESTRICT"),
                    _s("product_name", 180), _i("quantity"), _i("unit_price_minor"), _i("discount_minor"),
                    _i("commission_bps"), _i("commission_minor"), _i("line_total_minor"), _s("currency", 8))
    _ix(t, "order_id")

    t = "mp_payments"
    op.create_table(t, _id(), _fk("checkout_id", "mp_checkouts.id", "RESTRICT"), _s("provider", 32), _s("provider_ref", 160),
                    _i("amount_minor"), _s("currency", 8), _s("status", 20), _ts("verified_at", True), _ts("created_at"))
    _ix(t, "checkout_id", unique=True)

    t = "mp_payment_events"
    op.create_table(t, _id(), _fk("payment_id", "mp_payments.id", "RESTRICT"), _s("event_key", 180), _s("event_type", 40),
                    _s("payload_digest", 64), _ts("created_at"), sa.UniqueConstraint("event_key"))
    _ix(t, "payment_id")

    t = "mp_ledger_entries"
    op.create_table(t, _id(), _fk("vendor_id", "users.id", "RESTRICT", True), _fk("checkout_id", "mp_checkouts.id", "RESTRICT", True),
                    _fk("order_id", "mp_vendor_orders.id", "RESTRICT", True), _s("entry_type", 32), _i("amount_minor"),
                    _s("currency", 8), _s("reference", 180), _s("description", 500), _ts("created_at"),
                    sa.UniqueConstraint("reference", name="uq_mp_ledger_reference"))
    _ix(t, "vendor_id"); _ix(t, "checkout_id"); _ix(t, "order_id")
    _ix(t, "vendor_id", "currency", name="ix_mp_ledger_vendor")

    t = "mp_commission_rules"
    op.create_table(t, _id(), _s("scope", 16), _i("scope_id", True), _i("rate_bps"), _i("fixed_fee_minor"), _s("currency", 8),
                    _ts("effective_at"), _b("is_active"), _fk("created_by", "users.id", "RESTRICT"))
    _ix(t, "scope"); _ix(t, "scope_id")

    t = "mp_payout_profiles"
    op.create_table(t, _id(), _fk("vendor_id", "users.id", "CASCADE"), sa.Column("encrypted_details", sa.Text(), nullable=False),
                    _s("payout_method", 32), _s("verification_status", 24), _ts("updated_at"))
    _ix(t, "vendor_id", unique=True)

    t = "mp_payout_requests"
    op.create_table(t, _id(), _fk("vendor_id", "users.id", "RESTRICT"), _i("amount_minor"), _s("currency", 8), _s("status", 24),
                    _s("reference", 180), _s("transfer_reference", 180), _ts("paid_at", True), _s("reason", 500),
                    _s("internal_note", 1000), _fk("reviewed_by", "users.id", "SET NULL", True), _ts("created_at"),
                    _ts("updated_at"), sa.UniqueConstraint("reference"))
    _ix(t, "vendor_id"); _ix(t, "status")

    t = "mp_refunds"
    op.create_table(t, _id(), _fk("order_id", "mp_vendor_orders.id", "RESTRICT"), _fk("customer_id", "users.id", "RESTRICT"),
                    _i("amount_minor"), _s("reason", 1000), _s("status", 24), _fk("reviewed_by", "users.id", "SET NULL", True),
                    _s("provider_ref", 180), _ts("reviewed_at", True), _ts("created_at"))
    _ix(t, "order_id")

    t = "mp_shipping_records"
    op.create_table(t, _id(), _fk("order_id", "mp_vendor_orders.id", "RESTRICT"), _s("carrier", 100), _s("tracking_code", 180),
                    _s("status", 24), _ts("shipped_at", True), _ts("delivered_at", True), _ts("updated_at"))
    _ix(t, "order_id", unique=True)


def downgrade():
    for table in reversed(TABLES):
        op.drop_table(table)
