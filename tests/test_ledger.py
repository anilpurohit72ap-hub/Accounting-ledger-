from decimal import Decimal

from tests.conftest import make_org


def D(x):
    return Decimal(str(x))


def test_manual_journal_must_balance(us):
    cash = us.account("bank")["id"]
    equity = us.account("owner_equity")["id"]
    r = us.post("/journals", {"date": "2026-01-05", "lines": [
        {"account_id": cash, "debit": "100"}, {"account_id": equity, "credit": "90"}]})
    assert r.status_code == 400 and "unbalanced" in r.json()["detail"]

    je = us.ok("post", "/journals", {"date": "2026-01-05", "memo": "Owner investment", "lines": [
        {"account_id": cash, "debit": "10000"}, {"account_id": equity, "credit": "10000"}]})
    assert je["number"] == "JE-00001"
    tb = us.ok("get", "/reports/trial-balance", params={"as_of": "2026-12-31"})
    assert tb["balanced"] and D(tb["total_debit"]) == 10000


def test_reverse_manual_journal(us):
    cash, eq = us.account("bank")["id"], us.account("owner_equity")["id"]
    je = us.ok("post", "/journals", {"date": "2026-02-01", "lines": [
        {"account_id": cash, "debit": "50"}, {"account_id": eq, "credit": "50"}]})
    us.ok("post", f"/journals/{je['id']}/reverse")
    assert us.post(f"/journals/{je['id']}/reverse").status_code == 400
    assert D(us.account("bank")["balance"]) == 0


def test_us_invoice_sales_tax_and_payment(us):
    rate = us.ok("post", "/tax-rates", {"name": "CA 8.25%", "rate": "8.25"})
    cust = us.ok("post", "/contacts", {"kind": "customer", "name": "Acme Inc", "country": "US", "state_code": "CA"})
    inv = us.ok("post", "/invoices", {"contact_id": cust["id"], "issue_date": "2026-03-01", "lines": [
        {"description": "Widgets", "quantity": "3", "unit_price": "33.33", "tax_rate_id": rate["id"]},
        {"description": "Consulting", "quantity": "2", "unit_price": "150"}]})
    assert inv["status"] == "draft"
    assert D(inv["subtotal"]) == D("399.99") and D(inv["tax_total"]) == D("8.25") and D(inv["total"]) == D("408.24")
    # Drafts don't touch the ledger
    assert D(us.account("ar")["balance"]) == 0

    inv = us.ok("post", f"/invoices/{inv['id']}/post")
    assert inv["status"] == "open"
    assert D(us.account("ar")["balance"]) == D("408.24")
    assert D(us.account("sales_tax_payable")["balance"]) == D("8.25")

    us.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-03-10", "amount": "200"})
    assert us.ok("get", f"/invoices/{inv['id']}")["status"] == "partial"
    r = us.post(f"/invoices/{inv['id']}/payments", {"date": "2026-03-11", "amount": "500"})
    assert r.status_code == 400  # overpayment
    us.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-03-11", "amount": "208.24"})
    inv = us.ok("get", f"/invoices/{inv['id']}")
    assert inv["status"] == "paid" and D(inv["amount_due"]) == 0 and len(inv["payments"]) == 2
    assert D(us.account("ar")["balance"]) == 0
    assert D(us.account("bank")["balance"]) == D("408.24")


def test_us_bill_capitalizes_sales_tax(us):
    rate = us.ok("post", "/tax-rates", {"name": "NY 8.875%", "rate": "8.875"})
    vend = us.ok("post", "/contacts", {"kind": "vendor", "name": "Office Co", "country": "US", "state_code": "NY"})
    supplies = us.account("expenses")
    us.ok("post", "/bills?post=true", {"contact_id": vend["id"], "issue_date": "2026-04-01", "lines": [
        {"description": "Paper", "quantity": "1", "unit_price": "100", "tax_rate_id": rate["id"],
         "account_id": supplies["id"]}]})
    assert D(us.account("expenses")["balance"]) == D("108.88")
    assert D(us.account("ap")["balance"]) == D("108.88")
    assert D(us.account("sales_tax_payable")["balance"]) == 0


def test_india_gst_intra_vs_inter_state(india):
    gst18 = next(t for t in india.ok("get", "/tax-rates") if t["rate"] == "18")
    local = india.ok("post", "/contacts", {"kind": "customer", "name": "Pune Traders", "country": "IN",
                                            "state_code": "27", "tax_id": "27AABCU9603R1ZM"})
    other = india.ok("post", "/contacts", {"kind": "customer", "name": "Bengaluru Ltd", "country": "IN",
                                            "state_code": "29"})
    line = [{"description": "Software service", "hsn_sac": "998314", "quantity": "1",
             "unit_price": "10000", "tax_rate_id": gst18["id"]}]
    a = india.ok("post", "/invoices?post=true", {"contact_id": local["id"], "issue_date": "2026-05-02", "lines": line})
    b = india.ok("post", "/invoices?post=true", {"contact_id": other["id"], "issue_date": "2026-05-03", "lines": line})
    assert a["lines"][0]["tax_detail"] == {"output_cgst": "900.00", "output_sgst": "900.00"}
    assert b["lines"][0]["tax_detail"] == {"output_igst": "1800.00"}
    assert b["place_of_supply"] == "29"

    vend = india.ok("post", "/contacts", {"kind": "vendor", "name": "Mumbai Supplies", "country": "IN",
                                           "state_code": "27", "tax_id": "27AAACR5055K1Z5"})
    india.ok("post", "/bills?post=true", {"contact_id": vend["id"], "issue_date": "2026-05-04", "lines": [
        {"description": "Laptop repair", "quantity": "1", "unit_price": "5000", "tax_rate_id": gst18["id"]}]})

    tax = india.ok("get", "/reports/tax-summary", params={"start": "2026-05-01", "end": "2026-05-31"})
    assert D(tax["total_output_tax"]) == 3600
    assert D(tax["total_input_tax_credit"]) == 900
    assert D(tax["net_payable"]) == 2700
    reg = tax["sales_register"]
    assert [r["category"] for r in reg] == ["B2B", "B2C"]
    assert D(reg[0]["cgst"]) == 900 and D(reg[1]["igst"]) == 1800


def test_gstin_validation(client):
    from tests.conftest import signup
    tok = signup(client, "x@example.com")
    r = client.post("/api/orgs", headers={"Authorization": f"Bearer {tok}"},
                    json={"name": "Bad", "country": "IN", "state_code": "07", "tax_id": "27AAPFU0939F1ZV"})
    assert r.status_code == 422 and "does not match" in r.json()["detail"]


def test_foreign_currency_invoice_fx_gain(india):
    """Export invoice in USD from an INR company; rupee weakens before payment -> FX gain."""
    cust = india.ok("post", "/contacts", {"kind": "customer", "name": "US Client LLC", "country": "US",
                                           "state_code": "NY"})
    assert cust["currency"] == "USD"
    r = india.post("/invoices", {"contact_id": cust["id"], "issue_date": "2026-06-01",
                                 "lines": [{"description": "Dev work", "unit_price": "1000"}]})
    assert r.status_code == 400 and "exchange_rate" in r.json()["detail"]
    inv = india.ok("post", "/invoices?post=true", {"contact_id": cust["id"], "issue_date": "2026-06-01",
                                                    "exchange_rate": "85.50",
                                                    "lines": [{"description": "Dev work", "unit_price": "1000"}]})
    assert inv["place_of_supply"] == "96" and D(inv["total_base"]) == 85500
    india.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-06-20", "amount": "1000", "exchange_rate": "86.00"})
    assert D(india.account("ar")["balance"]) == 0
    assert D(india.account("bank")["balance"]) == 86000
    assert D(india.account("fx_gain_loss")["balance"]) == -500  # credit balance on expense = gain
    pl = india.ok("get", "/reports/profit-loss", params={"start": "2026-04-01", "end": "2027-03-31"})
    assert D(pl["net_profit"]) == 86000


def test_void_rules(us):
    cust = us.ok("post", "/contacts", {"kind": "customer", "name": "C", "country": "US", "state_code": "TX"})
    inv = us.ok("post", "/invoices?post=true", {"contact_id": cust["id"], "issue_date": "2026-07-01",
                                                 "lines": [{"description": "x", "unit_price": "100"}]})
    pay = us.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-07-02", "amount": "100"})
    assert us.post(f"/invoices/{inv['id']}/void").status_code == 400
    us.ok("post", f"/payments/{pay['id']}/void")
    assert us.ok("get", f"/invoices/{inv['id']}")["status"] == "open"
    us.ok("post", f"/invoices/{inv['id']}/void")
    assert D(us.account("ar")["balance"]) == 0 and D(us.account("sales")["balance"]) == 0
    assert D(us.account("bank")["balance"]) == 0
    # posted documents cannot be edited or deleted
    assert us.c.put(us.url(f"/invoices/{inv['id']}"), headers=us.h, json={"notes": "x"}).status_code == 400
    assert us.c.delete(us.url(f"/invoices/{inv['id']}"), headers=us.h).status_code == 400


def test_period_lock(us):
    us.ok("patch", "", {"lock_date": "2026-03-31"})
    cash, eq = us.account("bank")["id"], us.account("owner_equity")["id"]
    r = us.post("/journals", {"date": "2026-03-15", "lines": [
        {"account_id": cash, "debit": "1"}, {"account_id": eq, "credit": "1"}]})
    assert r.status_code == 400 and "locked" in r.json()["detail"]
    us.ok("post", "/journals", {"date": "2026-04-01", "lines": [
        {"account_id": cash, "debit": "1"}, {"account_id": eq, "credit": "1"}]})


def test_balance_sheet_balances_and_fiscal_year(india):
    cash, cap = india.account("bank")["id"], india.account("owner_equity")["id"]
    rent = india.account_by_code("6100")["id"]
    india.ok("post", "/journals", {"date": "2026-01-10", "lines": [
        {"account_id": cash, "debit": "500000"}, {"account_id": cap, "credit": "500000"}]})
    india.ok("post", "/journals", {"date": "2026-02-01", "lines": [  # FY 2025-26
        {"account_id": rent, "debit": "20000"}, {"account_id": cash, "credit": "20000"}]})
    india.ok("post", "/journals", {"date": "2026-05-01", "lines": [  # FY 2026-27
        {"account_id": rent, "debit": "25000"}, {"account_id": cash, "credit": "25000"}]})
    bs = india.ok("get", "/reports/balance-sheet", params={"as_of": "2026-06-30"})
    assert bs["balanced"]
    eq = {r["name"]: D(r["amount"]) for r in bs["equity"]}
    assert eq["Retained earnings (prior years, unclosed)"] == -20000
    assert eq["Current year earnings"] == -25000
    assert D(bs["total_assets"]) == 455000


def test_aging(us):
    cust = us.ok("post", "/contacts", {"kind": "customer", "name": "Late Payer", "country": "US", "state_code": "WA"})
    us.ok("post", "/invoices?post=true", {"contact_id": cust["id"], "issue_date": "2026-01-01", "due_date": "2026-01-31",
                                         "lines": [{"description": "a", "unit_price": "100"}]})
    us.ok("post", "/invoices?post=true", {"contact_id": cust["id"], "issue_date": "2026-03-01", "due_date": "2026-03-31",
                                         "lines": [{"description": "b", "unit_price": "50"}]})
    ag = us.ok("get", "/reports/aging", params={"type": "invoice", "as_of": "2026-04-15"})
    assert D(ag["totals"]["61-90"]) == 100 and D(ag["totals"]["1-30"]) == 50
    assert D(ag["grand_total"]) == 150


def test_tenant_isolation_and_roles(client, us):
    other = make_org(client, "US", "TX", email="other@example.com")
    # other user cannot see us's org
    assert other.c.get(f"/api/orgs/{us.org}/accounts", headers=other.h).status_code == 404
    # cannot use another org's account id in a journal
    foreign_acct = other.account("bank")["id"]
    r = us.post("/journals", {"date": "2026-01-01", "lines": [
        {"account_id": foreign_acct, "debit": "1"}, {"account_id": us.account("bank")["id"], "credit": "1"}]})
    assert r.status_code == 400
    # viewer can read but not write
    us.ok("post", "/members", {"email": "other@example.com", "role": "viewer"})
    viewer_url = f"/api/orgs/{us.org}"
    assert client.get(viewer_url + "/accounts", headers=other.h).status_code == 200
    r = client.post(viewer_url + "/contacts", headers=other.h,
                    json={"kind": "customer", "name": "x", "country": "US"})
    assert r.status_code == 403


def test_auth_required(client):
    assert client.get("/api/orgs").status_code == 401
