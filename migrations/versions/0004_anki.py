"""anki tables (decks, cards, reviews)

Revision ID: 0004
Revises: 0003
"""
from alembic import op
from app import models_registry  # noqa
from app.modules.impl.anki import AnkiCard, AnkiDeck, AnkiReview

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None
TABLES = (AnkiDeck, AnkiCard, AnkiReview)


def upgrade():
    for t in TABLES:
        t.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade():
    for t in reversed(TABLES):
        t.__table__.drop(bind=op.get_bind(), checkfirst=True)
