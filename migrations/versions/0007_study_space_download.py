"""ss_files.allow_download (برای دیتابیس‌هایی که 0006 را قبل از افزودن ستون اجرا کرده‌اند)

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("ss_files")}
    if "allow_download" not in cols:
        op.add_column("ss_files", sa.Column("allow_download", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("ss_files", "allow_download")
