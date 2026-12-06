"""Add per-file storage backend and Telegram metadata without changing file data."""
import os
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("files")}
    additions = [
        sa.Column("storage_backend", sa.String(length=20), nullable=True),
        sa.Column("telegram_file_id", sa.String(length=512), nullable=True),
        sa.Column("telegram_file_unique_id", sa.String(length=256), nullable=True),
        sa.Column("telegram_chat_id", sa.String(length=128), nullable=True),
        sa.Column("telegram_message_id", sa.BigInteger(), nullable=True),
        sa.Column("telegram_file_size", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
    ]
    for column in additions:
        if column.name not in columns:
            op.add_column("files", column)
    # Freeze the legacy backend for pre-existing rows at migration time. This prevents
    # changing STORAGE_BACKEND later from redirecting old file records to another store.
    selected = os.environ.get("STORAGE_BACKEND", "local").strip().lower()
    legacy = os.environ.get("LEGACY_STORAGE_BACKEND", selected).strip().lower()
    pending = bind.execute(sa.text("SELECT COUNT(*) FROM files WHERE storage_backend IS NULL")).scalar() or 0
    if selected == "telegram" and pending and "LEGACY_STORAGE_BACKEND" not in os.environ:
        raise RuntimeError("Set LEGACY_STORAGE_BACKEND to the backend used by existing files before switching STORAGE_BACKEND to telegram")
    if legacy not in {"local", "db", "s3"}:
        raise RuntimeError("LEGACY_STORAGE_BACKEND must be local, db, or s3")
    bind.execute(sa.text("UPDATE files SET storage_backend = :backend WHERE storage_backend IS NULL"), {"backend": legacy})


def downgrade():
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("files")}
    for name in ("sha256", "telegram_file_size", "telegram_message_id", "telegram_chat_id",
                 "telegram_file_unique_id", "telegram_file_id", "storage_backend"):
        if name in columns:
            op.drop_column("files", name)
