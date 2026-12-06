"""User management flags and reusable module-access templates.

Revision ID: 0010
Revises: 0009
"""
import sqlalchemy as sa
from alembic import op
from app import models_registry  # noqa: F401

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("users")}
    if "must_change_password" not in columns:
        op.add_column("users", sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()))
    if "password_changed_at" not in columns:
        op.add_column("users", sa.Column("password_changed_at", sa.DateTime(), nullable=True))
    if "module_access_managed" not in columns:
        op.add_column("users", sa.Column("module_access_managed", sa.Boolean(), nullable=False, server_default=sa.false()))
    from app.users.models import ModuleAccessTemplate
    ModuleAccessTemplate.__table__.create(bind=bind, checkfirst=True)


def downgrade():
    bind = op.get_bind()
    from app.users.models import ModuleAccessTemplate
    ModuleAccessTemplate.__table__.drop(bind=bind, checkfirst=True)
    columns = {c["name"] for c in sa.inspect(bind).get_columns("users")}
    for name in ("module_access_managed", "password_changed_at", "must_change_password"):
        if name in columns:
            op.drop_column("users", name)
