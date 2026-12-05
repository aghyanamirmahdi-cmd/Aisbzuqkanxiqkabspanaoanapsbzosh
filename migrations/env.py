import os
from alembic import context
from app import models_registry  # noqa
from app.core.db import Base, make_engine

target_metadata = Base.metadata


def run():
    engine = make_engine(os.environ["DATABASE_URL"])
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run()
