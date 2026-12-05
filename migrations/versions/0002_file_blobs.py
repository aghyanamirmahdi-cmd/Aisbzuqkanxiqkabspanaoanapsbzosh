"""file_blobs table

Revision ID: 0002
Revises: 0001
"""
from alembic import op
from app import models_registry  # noqa
from app.files.models import FileBlob

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    FileBlob.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade():
    FileBlob.__table__.drop(bind=op.get_bind(), checkfirst=True)
