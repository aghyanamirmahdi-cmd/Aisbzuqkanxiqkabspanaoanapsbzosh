"""StudySpace S4: ستون‌های حضور/جلسه/نگاه زنده، منبع لاگ مطالعه، تایمر شخصی و نتیجه‌ی تست

برای دیتابیس‌هایی که 0006 را پیش از S4 اجرا کرده‌اند ستون‌ها را فقط در صورت نبودن اضافه می‌کند
و جدول‌های تازه را checkfirst می‌سازد (ایمن برای اجرای دوباره).

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op
from app import models_registry  # noqa
from app.modules.impl.study_space.models import SSPersonalTimer, SSTestResult

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_B = lambda: sa.Boolean()
_COLS = {
    "ss_members": [
        ("file_id", sa.Integer(), None),
        ("timer_joined", _B(), sa.false()),
        ("share_live", _B(), sa.false()),
        ("watch_uid", sa.Integer(), None),
        ("watch_at", sa.DateTime(), None),
        ("session_started_at", sa.DateTime(), None),
        ("session_from_page", sa.Integer(), None),
    ],
    "ss_study_logs": [
        ("source", sa.String(10), sa.text("'room'")),
        ("page_from", sa.Integer(), None),
        ("page_to", sa.Integer(), None),
    ],
}


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for table, cols in _COLS.items():
        have = {c["name"] for c in insp.get_columns(table)}
        for name, typ, default in cols:
            if name not in have:
                op.add_column(table, sa.Column(name, typ, nullable=default is None, server_default=default))
    for t in (SSPersonalTimer, SSTestResult):
        t.__table__.create(bind=bind, checkfirst=True)


def downgrade():
    bind = op.get_bind()
    for t in (SSTestResult, SSPersonalTimer):
        t.__table__.drop(bind=bind, checkfirst=True)
    for table, cols in _COLS.items():
        for name, _, _ in cols:
            op.drop_column(table, name)
