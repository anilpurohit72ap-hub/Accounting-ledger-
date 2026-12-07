"""Alembic environment. Uses the app's engine and models, so DATABASE_URL drives everything.

Create a new migration after changing app/models.py:
    alembic revision --autogenerate -m "describe the change"
Migrations run automatically when the server starts (app.main.init_db).
"""
from alembic import context

from app import models  # noqa: F401 - registers every table on Base.metadata
from app.db import Base, engine

target_metadata = Base.metadata


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata,
                      render_as_batch=connection.dialect.name == "sqlite",  # SQLite cannot ALTER most things
                      compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


conn = context.config.attributes.get("connection")
if conn is not None:  # called from init_db with an open connection (holding the advisory lock)
    run(conn)
else:
    with engine.connect() as c:
        run(c)
        c.commit()
