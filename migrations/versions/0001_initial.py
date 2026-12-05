"""initial schema

Revision ID: 0001
Revises:
"""
from alembic import op
from app import models_registry  # noqa
from app.core.db import Base

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # مایگریشن اولیه: ساخت کل اسکیمای فعلی. تغییرات بعدی با `alembic revision --autogenerate` اضافه شود.
    Base.metadata.create_all(bind=op.get_bind())


def downgrade():
    Base.metadata.drop_all(bind=op.get_bind())
