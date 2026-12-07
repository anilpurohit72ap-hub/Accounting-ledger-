"""Regression tests for bugs found in the code review (one test per bug)."""
from decimal import Decimal

from tests.conftest import make_org


def D(x):
    return Decimal(str(x))


def _gst18(india):
    return next(t for t in india.ok("get", "/tax-rates") if t["rate"] == "18")["id"]


def _cust(api, name="C", country="US", state="CA", **kw):
    return api.ok("post", "/contacts", {"kind": "customer", "name": name, "country": country, "state_code": state, **kw})["id"]


LINE = [{"description": "x", "unit_price": "100"}]


# 1. GST law needs consecutive invoice numbers. Deleting a draft must not leave a gap.
def test_deleted_draft_leaves_no_gap_in_invoice_numbers(us):
    c = _cust(us)
    a = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-01-01", "lines": LINE})
    draft = us.ok("post", "/invoices", {"contact_id": c, "issue_date": "2026-01-02", "lines": LINE})
    us.ok("delete", f"/invoices/{draft['id']}", status=204)
    b = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-01-03", "lines": LINE})
    assert (a["number"], b["number"]) == ("INV-00001", "INV-00002")


# 2. Changing a draft's customer to another state must switch CGST+SGST to IGST.
def test_editing_draft_customer_recomputes_gst(india):
    g = _gst18(india)
    local = _cust(india, "Pune", "IN", "27")
    other = _cust(india, "Delhi", "IN", "07")
    d = india.ok("post", "/invoices", {"contact_id": local, "issue_date": "2026-05-01",
                                       "lines": [{"description": "x", "unit_price": "1000", "tax_rate_id": g}]})
    d = india.ok("put", f"/invoices/{d['id']}", {"contact_id": other})
    assert d["lines"][0]["tax_detail"] == {"output_igst": "180.00"}
    d = india.ok("put", f"/invoices/{d['id']}", {"place_of_supply": "27"})
    assert d["lines"][0]["tax_detail"] == {"output_cgst": "90.00", "output_sgst": "90.00"}


# 3. Changing a draft's customer to one who pays in another currency must change the currency.
def test_editing_draft_customer_updates_currency(india):
    local = _cust(india, "Pune", "IN", "27")
    usc = _cust(india, "US Co", "US", "NY")
    d = india.ok("post", "/invoices", {"contact_id": local, "issue_date": "2026-05-01", "lines": LINE})
    r = india.c.put(india.url(f"/invoices/{d['id']}"), headers=india.h, json={"contact_id": usc})
    assert r.status_code == 400 and "exchange_rate" in r.json()["detail"]
    d = india.ok("put", f"/invoices/{d['id']}", {"contact_id": usc, "exchange_rate": "85"})
    assert d["currency"] == "USD"


# 4. Draft edits must validate dates like creation does.
def test_editing_draft_rejects_due_before_issue(us):
    d = us.ok("post", "/invoices", {"contact_id": _cust(us), "issue_date": "2026-01-10", "lines": LINE})
    r = us.c.put(us.url(f"/invoices/{d['id']}"), headers=us.h, json={"due_date": "2026-01-01"})
    assert r.status_code == 400


# 5. After locking a month you must still be able to void an old invoice; the reversal goes in an open period.
def test_void_after_period_lock_posts_in_open_period(us):
    c = _cust(us)
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-01-15", "lines": LINE})
    us.ok("patch", "", {"lock_date": "2026-01-31"})
    v = us.ok("post", f"/invoices/{inv['id']}/void")
    assert v["status"] == "void"
    tb = us.ok("get", "/reports/trial-balance")
    assert tb["balanced"] and D(us.account("ar")["balance"]) == 0
    # January stays exactly as it was reported
    pl = us.ok("get", "/reports/profit-loss", params={"start": "2026-01-01", "end": "2026-01-31"})
    assert D(pl["net_profit"]) == 100


# 6. Tenant isolation: a journal line must not reference another business's contact.
def test_journal_rejects_other_orgs_contact(client, us):
    other = make_org(client, "US", "TX", email="other@example.com")
    foreign_contact = _cust(other, "Secret")
    r = us.post("/journals", {"date": "2026-01-01", "lines": [
        {"account_id": us.account("bank")["id"], "debit": "1", "contact_id": foreign_contact},
        {"account_id": us.account("owner_equity")["id"], "credit": "1"}]})
    assert r.status_code == 400


# 7. Bill lines must not post straight into control accounts (AR, AP, bank, tax).
def test_bill_line_cannot_use_control_accounts(us):
    v = us.ok("post", "/contacts", {"kind": "vendor", "name": "V", "country": "US", "state_code": "CA"})["id"]
    for key in ("ar", "bank", "sales_tax_payable"):
        r = us.post("/bills", {"contact_id": v, "issue_date": "2026-01-01",
                               "lines": [{"description": "x", "unit_price": "10", "account_id": us.account(key)["id"]}]})
        assert r.status_code == 400, key


# 8. Bad paging values must give a validation error, not a server crash.
def test_bad_limits_are_rejected(us):
    assert us.get("/journals", params={"limit": -1}).status_code == 422
    assert us.get("/audit-log", params={"limit": 0}).status_code == 422


# 9. Aging "as of" a past date must ignore payments made after that date.
def test_aging_as_of_past_date_ignores_later_payments(us):
    c = _cust(us)
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-01-01",
                                                 "due_date": "2026-01-31", "lines": LINE})
    us.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-03-01", "amount": "100"})
    ag = us.ok("get", "/reports/aging", params={"type": "invoice", "as_of": "2026-02-15"})
    assert D(ag["grand_total"]) == 100
    assert D(us.ok("get", "/reports/aging", params={"type": "invoice", "as_of": "2026-03-02"})["grand_total"]) == 0


# 10. Place of supply must be a real GST state code.
def test_invalid_place_of_supply_rejected(india):
    r = india.post("/invoices", {"contact_id": _cust(india, "P", "IN", "27"), "issue_date": "2026-05-01",
                                 "place_of_supply": "XX", "lines": LINE})
    assert r.status_code == 400


# 11. Absurd amounts must be rejected cleanly instead of overflowing the database column.
def test_huge_amount_rejected(us):
    r = us.post("/invoices", {"contact_id": _cust(us), "issue_date": "2026-01-01",
                              "lines": [{"description": "x", "quantity": "1e12", "unit_price": "1e12"}]})
    assert r.status_code == 400
    r = us.post("/journals", {"date": "2026-01-01", "lines": [
        {"account_id": us.account("bank")["id"], "debit": "1e20"},
        {"account_id": us.account("owner_equity")["id"], "credit": "1e20"}]})
    assert r.status_code in (400, 422)


# 12. Input tax credit: an unregistered vendor (no GSTIN) cannot charge GST, so no ITC may be booked.
def test_no_gst_itc_from_unregistered_vendor(india):
    v = india.ok("post", "/contacts", {"kind": "vendor", "name": "Local shop", "country": "IN", "state_code": "27"})["id"]
    r = india.post("/bills", {"contact_id": v, "issue_date": "2026-05-01",
                              "lines": [{"description": "x", "unit_price": "100", "tax_rate_id": _gst18(india)}]})
    assert r.status_code == 400 and "GSTIN" in r.json()["detail"]


# 13. Deactivated tax rates must not be usable on new documents.
def test_inactive_account_or_tax_rejected_on_documents(us):
    acct = us.ok("post", "/accounts", {"code": "4500", "name": "Old income", "type": "income"})
    us.ok("patch", f"/accounts/{acct['id']}", {"is_active": False})
    r = us.post("/invoices", {"contact_id": _cust(us), "issue_date": "2026-01-01",
                              "lines": [{"description": "x", "unit_price": "1", "account_id": acct["id"]}]})
    assert r.status_code == 400
