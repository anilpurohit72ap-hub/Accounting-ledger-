"""Schema migrations: a fresh database and a database from before migrations both end up
exactly matching the models."""
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app import models  # noqa: F401
from app.db import Base
from app.main import init_db


def _head():
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parents[1] / "app" / "migrations"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def _diff(eng):
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def test_fresh_database_matches_models(tmp_path):
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    init_db(eng)
    assert _diff(eng) == []
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == _head()
    init_db(eng)  # running again is a no-op


def test_legacy_database_is_upgraded_without_losing_data(tmp_path):
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    Base.metadata.create_all(eng)  # how versions before migrations created the schema
    with eng.begin() as conn:  # make it look like an older version
        conn.execute(sa.text("DROP TABLE payment_links"))
        conn.execute(sa.text("ALTER TABLE documents DROP COLUMN emailed_at"))
        conn.execute(sa.text("ALTER TABLE users DROP COLUMN token_version"))
        conn.execute(sa.text("ALTER TABLE users DROP COLUMN totp_enabled"))
        conn.execute(sa.text("INSERT INTO users (email, name, password_hash, created_at) "
                             "VALUES ('a@b.co', 'A', 'x', CURRENT_TIMESTAMP)"))
    init_db(eng)
    insp = sa.inspect(eng)
    assert "payment_links" in insp.get_table_names()
    assert "emailed_at" in {c["name"] for c in insp.get_columns("documents")}
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT email, token_version FROM users")).one() == ("a@b.co", 0)
        assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == _head()
