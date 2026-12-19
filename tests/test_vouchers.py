"""Payment, receipt and contra vouchers (money in or out without an invoice or bill)."""
from tests.test_documents_v2 import customer, vendor


def acct(api, name):
    return next(a for a in api.ok("get", "/accounts") if a["name"] == name)["id"]


def bal(api, name):
    tb = api.ok("get", "/reports/trial-balance")
    row = next((r for r in tb["rows"] if r["name"] == name), None)
    return 0 if row is None else float(row["debit"]) - float(row["credit"])


def test_payment_voucher_splits_expenses_and_posts(india):
    cash, rent, elec = acct(india, "Cash in Hand"), acct(india, "Rent"), acct(india, "Electricity")
    v = india.ok("post", "/vouchers", {
        "kind": "payment", "date": "2026-12-05", "cash_account_id": cash, "narration": "December",
        "lines": [{"account_id": rent, "amount": "8000"}, {"account_id": elec, "amount": "1250.50", "description": "Bijli bill"}]})
    assert v["number"] == "PV-00001" and v["amount"] == "9250.50" and v["status"] == "posted"
    assert v["cash_account_name"] == "Cash in Hand" and len(v["lines"]) == 2
    je = india.ok("get", f"/journals/{v['journal_entry_id']}")
    assert je["source_type"] == "voucher"
    assert bal(india, "Rent") == 8000 and bal(india, "Electricity") == 1250.5 and bal(india, "Cash in Hand") == -9250.5
    # system entries cannot be reversed from the journal screen, only by voiding the voucher
    assert india.post(f"/journals/{je['id']}/reverse").status_code == 400

    india.ok("post", f"/vouchers/{v['id']}/void")
    assert india.ok("get", f"/vouchers/{v['id']}")["status"] == "void"
    assert bal(india, "Rent") == 0 and bal(india, "Cash in Hand") == 0
    assert india.post(f"/vouchers/{v['id']}/void").status_code == 400
    assert india.ok("post", "/vouchers", {"kind": "payment", "date": "2026-12-06", "cash_account_id": cash,
                                          "lines": [{"account_id": rent, "amount": "1"}]})["number"] == "PV-00002"


def test_receipt_voucher_advance_from_customer(india):
    bank, ar = acct(india, "Bank Account"), acct(india, "Trade Receivables (Sundry Debtors)")
    c = customer(india, "Advance Wala")
    body = {"kind": "receipt", "date": "2026-12-05", "cash_account_id": bank, "method": "UPI", "reference": "UTR123",
            "lines": [{"account_id": ar, "amount": "5000"}]}
    r = india.post("/vouchers", body)
    assert r.status_code == 400 and "party" in r.json()["detail"]
    v = india.ok("post", "/vouchers", {**body, "contact_id": c})
    assert v["number"] == "RV-00001" and v["contact_name"] == "Advance Wala"
    assert bal(india, "Bank Account") == 5000 and bal(india, "Trade Receivables (Sundry Debtors)") == -5000
    je = india.ok("get", f"/journals/{v['journal_entry_id']}")
    assert all(ln["contact_id"] == c for ln in je["lines"])


def test_contra_moves_cash_to_bank(india):
    cash, bank, rent = acct(india, "Cash in Hand"), acct(india, "Bank Account"), acct(india, "Rent")
    v = india.ok("post", "/vouchers", {"kind": "contra", "date": "2026-12-05", "cash_account_id": cash,
                                       "lines": [{"account_id": bank, "amount": "20000"}]})
    assert v["number"] == "CV-00001"
    assert bal(india, "Bank Account") == 20000 and bal(india, "Cash in Hand") == -20000
    bad = [
        {"kind": "contra", "cash_account_id": cash, "lines": [{"account_id": rent, "amount": "1"}]},        # not cash/bank
        {"kind": "contra", "cash_account_id": cash, "lines": [{"account_id": cash, "amount": "1"}]},       # same account
        {"kind": "payment", "cash_account_id": cash, "lines": [{"account_id": bank, "amount": "1"}]},      # use contra
        {"kind": "payment", "cash_account_id": rent, "lines": [{"account_id": rent, "amount": "1"}]},      # pay from rent?
        {"kind": "payment", "cash_account_id": cash, "lines": [{"account_id": rent, "amount": "0"}]},
        {"kind": "payment", "cash_account_id": cash, "lines": []},
        {"kind": "payment", "cash_account_id": cash, "lines": [{"account_id": rent, "amount": "1e20"}]},
        {"kind": "other", "cash_account_id": cash, "lines": [{"account_id": rent, "amount": "1"}]},
    ]
    for b in bad:
        r = india.post("/vouchers", {"date": "2026-12-05", **b})
        assert r.status_code in (400, 422), (b, r.status_code, r.text)


def test_vouchers_respect_lock_date_roles_and_other_businesses(india, client):
    from tests.conftest import make_org
    cash, rent = acct(india, "Cash in Hand"), acct(india, "Rent")
    v = india.ok("post", "/vouchers", {"kind": "payment", "date": "2026-11-05", "cash_account_id": cash,
                                       "lines": [{"account_id": rent, "amount": "100"}]})
    other = make_org(client, "IN", "27", email="other@example.com")
    assert other.get(f"/vouchers/{v['id']}").status_code == 404
    assert other.post("/vouchers", {"kind": "payment", "date": "2026-11-05", "cash_account_id": cash,
                                    "lines": [{"account_id": rent, "amount": "1"}]}).status_code == 400
    assert [x["number"] for x in india.ok("get", "/vouchers?kind=payment")] == ["PV-00001"]
    assert india.ok("get", "/vouchers?kind=receipt") == []
    vend = vendor(india, "Supplier")
    india.ok("post", "/vouchers", {"kind": "payment", "date": "2026-11-06", "cash_account_id": cash, "contact_id": vend,
                                   "lines": [{"account_id": acct(india, "Trade Payables (Sundry Creditors)"), "amount": "300"}]})
    r = india.c.patch(f"/api/orgs/{india.org}", headers=india.h, json={"lock_date": "2026-11-30"})
    assert r.status_code == 200, r.text
    assert india.post("/vouchers", {"kind": "payment", "date": "2026-11-10", "cash_account_id": cash,
                                        "lines": [{"account_id": rent, "amount": "1"}]}).status_code == 400
    voided = india.ok("post", f"/vouchers/{v['id']}/void")  # reversal goes into the next open day
    assert voided["status"] == "void"
    rev = [j for j in india.ok("get", "/journals?source_type=voucher") if j["reverses_id"]]
    assert rev and rev[0]["date"] > "2026-11-30"
