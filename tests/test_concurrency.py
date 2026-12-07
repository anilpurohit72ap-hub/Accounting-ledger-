"""Concurrency tests. They need a real multi-connection database, so they run only when
TEST_DATABASE_URL points at PostgreSQL."""
import os
import threading
from datetime import date
from decimal import Decimal

import pytest

from app.db import SessionLocal, engine
from app.models import Document, Organization
from app.services import documents as docs
from app.services.ledger import LedgerError

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="needs PostgreSQL")


def _parallel(n, fn):
    barrier, results = threading.Barrier(n), [None] * n

    def run(i):
        db = SessionLocal()
        try:
            barrier.wait()
            results[i] = fn(db, i)
            db.commit()
        except Exception as e:  # noqa: BLE001
            db.rollback()
            results[i] = e
        finally:
            db.close()
    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads: t.start()
    for t in threads: t.join()
    return results


def _setup(us):
    cust = us.ok("post", "/contacts", {"kind": "customer", "name": "Acme", "country": "US", "state_code": "NY"})
    return cust["id"]


def test_parallel_invoices_get_unique_gap_free_numbers(us):
    cust = _setup(us)

    def make(db, i):
        org = db.get(Organization, us.org)
        d = docs.create_document(db, org, "invoice", {"contact_id": cust, "issue_date": date(2026, 12, 1),
                                 "lines": [{"description": f"x{i}", "quantity": 1, "unit_price": "10"}]}, None)
        docs.post_document(db, org, d, None)
        return d.number
    nums = _parallel(30, make)
    assert all(isinstance(n, str) for n in nums), nums
    assert sorted(nums) == [f"INV-{i:05d}" for i in range(1, 31)]
    tb = us.ok("get", "/reports/trial-balance")
    assert tb["balanced"] and Decimal(tb["total_debit"]) == 300


def test_parallel_payments_cannot_overpay(us):
    cust = _setup(us)
    inv = us.ok("post", "/invoices?post=true", {"contact_id": cust, "issue_date": "2026-12-01",
                                                 "lines": [{"description": "x", "unit_price": "100"}]})

    def pay(db, i):
        org = db.get(Organization, us.org)
        doc = db.get(Document, inv["id"])
        return docs.record_payment(db, org, doc, {"date": date(2026, 12, 2), "amount": "60"}, None).number
    res = _parallel(5, pay)
    ok = [r for r in res if isinstance(r, str)]
    assert len(ok) == 1, res  # only one 60.00 payment fits in a 100.00 invoice
    assert all(isinstance(r, LedgerError) for r in res if not isinstance(r, str))
    final = us.ok("get", f"/invoices/{inv['id']}")
    assert Decimal(final["amount_paid"]) == 60 and final["status"] == "partial"
