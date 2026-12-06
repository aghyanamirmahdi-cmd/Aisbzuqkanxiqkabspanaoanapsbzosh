"""Question Bank module tables.

Revision ID: 0009
Revises: 0008
"""
from alembic import op
from app import models_registry  # noqa: F401
from app.modules.impl.question_bank import models as qb

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None

TABLES = [qb.QBDemoBatch.__table__, qb.QBSubject.__table__, qb.QBCategory.__table__, qb.QBDifficulty.__table__,
          qb.QBQuestion.__table__, qb.QBQuestionOption.__table__, qb.QBQuestionMedia.__table__, qb.QBQuestionSubmission.__table__,
          qb.QBReviewEvent.__table__, qb.QBUserAccess.__table__, qb.QBUserScope.__table__,
          qb.QBExam.__table__, qb.QBExamVersion.__table__, qb.QBExamVersionQuestion.__table__,
          qb.QBExamAccess.__table__, qb.QBAttempt.__table__, qb.QBAttemptAnswer.__table__, qb.QBAttemptGrade.__table__,
          qb.QBImportBatch.__table__, qb.QBActivityLog.__table__]

def upgrade():
    bind = op.get_bind()
    for table in TABLES:
        table.create(bind=bind, checkfirst=True)

def downgrade():
    bind = op.get_bind()
    for table in reversed(TABLES):
        table.drop(bind=bind, checkfirst=True)
