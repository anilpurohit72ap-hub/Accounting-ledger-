from app import config


def test_host_database_addresses_use_psycopg(monkeypatch):
    for given in ("postgres://u:p@h:5432/db", "postgresql://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"):
        monkeypatch.setenv("DATABASE_URL", given)
        assert config._database_url() == "postgresql+psycopg://u:p@h:5432/db"
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./x.db")
    assert config._database_url() == "sqlite:///./x.db"
