"""Inputs found by an automated security scan (OWASP ZAP) that used to crash the server.

They must be refused with a 4xx answer, never a 500. Most of these only fail on PostgreSQL,
which is stricter than SQLite about numbers, lengths and NUL characters."""


def test_huge_ids_are_refused_cleanly(us):
    for path in ("/invoices/8721701132977670844", "/contacts/4002500006731279693", "/items/5716921560501672839",
                 "/journals/6481009702335839321", "/reports/general-ledger/7726468933081929299"):
        r = us.get(path)
        assert 400 <= r.status_code < 500, (path, r.status_code)
    r = us.c.get("/api/orgs/5856011097950310763", headers=us.h)
    assert 400 <= r.status_code < 500


def test_long_and_nul_text_is_refused_cleanly(us):
    assert us.post("/tax-rates", json={"name": "x" * 101, "rate": "5"}).status_code == 422
    r = us.post("/contacts", json={"name": "bad\x00name", "kind": "customer", "country": "US"})
    assert 400 <= r.status_code < 500 or r.status_code == 201  # SQLite stores it; PostgreSQL must refuse with 400
