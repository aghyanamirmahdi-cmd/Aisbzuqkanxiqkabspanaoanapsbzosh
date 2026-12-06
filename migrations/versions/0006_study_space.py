"""study space tables (ss_*)

Revision ID: 0006
Revises: 0005
"""
from alembic import op
from app import models_registry  # noqa
from app.modules.impl.study_space.models import TABLES

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    for t in TABLES:
        t.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade():
    for t in reversed(TABLES):
        t.__table__.drop(bind=op.get_bind(), checkfirst=True)
