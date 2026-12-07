"""StudySpace S5: ستون cover_v برای تصویر کاور اتاق (فقط در صورت نبودن اضافه می‌شود)

Revision ID: 0015
Revises: 0014
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if "cover_v" not in {c["name"] for c in insp.get_columns("ss_rooms")}:
        op.add_column("ss_rooms", sa.Column("cover_v", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("ss_rooms", "cover_v")
