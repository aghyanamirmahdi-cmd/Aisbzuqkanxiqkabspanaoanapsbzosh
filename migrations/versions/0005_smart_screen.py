"""smart screen tables (screening_*)

Revision ID: 0005
Revises: 0004
"""
from alembic import op
from app import models_registry  # noqa
from app.modules.impl.smart_screen.models import TABLES

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    # TABLES به ترتیب وابستگی FK است (projects اول)؛ checkfirst برای اجرای مجدد امن
    for t in TABLES:
        t.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade():
    for t in reversed(TABLES):
        t.__table__.drop(bind=op.get_bind(), checkfirst=True)
