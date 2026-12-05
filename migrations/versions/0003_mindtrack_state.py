"""mindtrack_states table

Revision ID: 0003
Revises: 0002
"""
from alembic import op
from app import models_registry  # noqa
from app.modules.impl.mindtrack import MindtrackState

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    MindtrackState.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade():
    MindtrackState.__table__.drop(bind=op.get_bind(), checkfirst=True)
