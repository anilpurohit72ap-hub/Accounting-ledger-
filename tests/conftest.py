import os

# Set TEST_DATABASE_URL to run the suite against PostgreSQL (default: in-memory SQLite).
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite://")
os.environ["RUN_SCHEDULER"] = "0"
os.environ.setdefault("SECRET_KEY", "test-secret-key-that-is-at-least-32-bytes")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


class Api:
    def __init__(self, client, token, org_id=None):
        self.c, self.h, self.org = client, {"Authorization": f"Bearer {token}"}, org_id

    def url(self, path):
        return f"/api/orgs/{self.org}{path}" if self.org else f"/api{path}"

    def get(self, path, **kw):
        return self.c.get(self.url(path), headers=self.h, **kw)

    def post(self, path, json=None, **kw):
        return self.c.post(self.url(path), headers=self.h, json=json, **kw)

    def ok(self, method, path, json=None, status=(200, 201), **kw):
        if json is not None:
            kw["json"] = json
        r = getattr(self.c, method)(self.url(path), headers=self.h, **kw)
        assert r.status_code in (status if isinstance(status, tuple) else (status,)), r.text
        return r.json() if r.content else None

    def account(self, key):
        return next(a for a in self.ok("get", "/accounts") if a["system_key"] == key)

    def account_by_code(self, code):
        return next(a for a in self.ok("get", "/accounts") if a["code"] == code)


def signup(client, email="owner@example.com"):
    r = client.post("/api/auth/register", json={"email": email, "name": "Owner", "password": "password123"})
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def make_org(client, country="US", state="CA", email="owner@example.com", tax_id=None):
    token = signup(client, email)
    r = client.post("/api/orgs", headers={"Authorization": f"Bearer {token}"},
                    json={"name": f"Test {country}", "country": country, "state_code": state, "tax_id": tax_id})
    assert r.status_code == 201, r.text
    return Api(client, token, r.json()["id"])


@pytest.fixture()
def us(client):
    return make_org(client, "US", "CA")


@pytest.fixture()
def india(client):
    return make_org(client, "IN", "27", email="in@example.com", tax_id="27AAPFU0939F1ZV")
