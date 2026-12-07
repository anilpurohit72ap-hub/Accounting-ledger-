"""Credit/debit notes, quotes, recurring invoices, round-off, TDS, items and inventory."""
from datetime import date
from decimal import Decimal

import pytest

from app.db import SessionLocal
from app.services import recurring


def D(x):
    return Decimal(str(x))


def integrity(api):
    """Ledger control accounts must agree with the documents and stock behind them."""
    acc = {a["system_key"]: D(a["balance"]) for a in api.ok("get", "/accounts") if a["system_key"]}
    ar = D(api.ok("get", "/reports/aging", params={"type": "invoice", "as_of": "2030-01-01"})["grand_total"])
    ap = D(api.ok("get", "/reports/aging", params={"type": "bill", "as_of": "2030-01-01"})["grand_total"])
    assert acc["ar"] == ar, f"AR ledger {acc['ar']} != open documents {ar}"
    assert acc["ap"] == ap, f"AP ledger {acc['ap']} != open documents {ap}"
    stock = D(api.ok("get", "/reports/stock", params={"as_of": "2030-01-01"})["total_value"])
    assert acc.get("inventory", D(0)) == stock, f"Inventory ledger {acc.get('inventory')} != stock {stock}"
    assert api.ok("get", "/reports/trial-balance")["balanced"]
    assert api.ok("get", "/reports/balance-sheet")["balanced"]


def gst(api, rate):
    return next(t for t in api.ok("get", "/tax-rates") if t["rate"] == str(rate))["id"]


def customer(api, name="Cust", country="IN", state="27", **kw):
    return api.ok("post", "/contacts", {"kind": "customer", "name": name, "country": country, "state_code": state, **kw})["id"]


def vendor(api, name="Vend", country="IN", state="27", **kw):
    return api.ok("post", "/contacts", {"kind": "vendor", "name": name, "country": country, "state_code": state, **kw})["id"]


GSTIN_V = "27AAACR5055K1Z5"


# ---------------------------------------------------------------- credit notes
def test_credit_note_gst_reverses_tax_and_applies_to_invoice(india):
    c, g = customer(india), gst(india, 18)
    inv = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-05-01",
                   "lines": [{"description": "Widgets", "quantity": "10", "unit_price": "1000", "tax_rate_id": g}]})
    assert D(inv["total"]) == 11800
    r = india.post("/credit-notes", {"contact_id": c, "issue_date": "2026-05-10",
                                     "lines": [{"description": "Return", "unit_price": "100"}]})
    assert r.status_code == 400 and "original invoice" in r.json()["detail"]
    cn = india.ok("post", "/credit-notes?post=true", {"contact_id": c, "issue_date": "2026-05-10", "original_id": inv["id"],
                  "lines": [{"description": "2 widgets returned", "quantity": "2", "unit_price": "1000", "tax_rate_id": g}]})
    assert cn["number"] == "CN-00001" and cn["original_number"] == inv["number"]
    assert cn["lines"][0]["tax_detail"] == {"output_cgst": "180.00", "output_sgst": "180.00"}
    assert cn["status"] == "paid" and D(cn["amount_credited"]) == 2360  # fully applied
    inv = india.ok("get", f"/invoices/{inv['id']}")
    assert inv["status"] == "partial" and D(inv["amount_due"]) == 9440
    tax = india.ok("get", "/reports/tax-summary", params={"start": "2026-05-01", "end": "2026-05-31"})
    assert D(tax["total_output_tax"]) == 1800 - 360
    integrity(india)
    # cannot credit more than the invoice
    r = india.post("/credit-notes", {"contact_id": c, "issue_date": "2026-05-11", "original_id": inv["id"],
                                     "lines": [{"description": "too much", "unit_price": "9000", "tax_rate_id": g}]})
    assert r.status_code == 400 and "cannot exceed" in r.json()["detail"]
    # the invoice cannot be voided while a credit note references it; voiding the note releases it
    assert india.post(f"/invoices/{inv['id']}/void").status_code == 400
    india.ok("post", f"/credit-notes/{cn['id']}/void")
    assert D(india.ok("get", f"/invoices/{inv['id']}")["amount_due"]) == 11800
    integrity(india)


def test_credit_note_on_paid_invoice_is_refunded(us):
    c = customer(us, country="US", state="CA")
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-02-01",
                                                 "lines": [{"description": "x", "unit_price": "500"}]})
    us.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-02-02", "amount": "500"})
    cn = us.ok("post", "/credit-notes?post=true", {"contact_id": c, "issue_date": "2026-02-05", "original_id": inv["id"],
                                                    "lines": [{"description": "discount", "unit_price": "50"}]})
    assert cn["status"] == "open" and D(cn["amount_due"]) == 50  # nothing to apply to
    integrity(us)
    us.ok("post", f"/credit-notes/{cn['id']}/payments", {"date": "2026-02-06", "amount": "50"})  # refund
    assert D(us.account("bank")["balance"]) == 450
    assert us.ok("get", f"/credit-notes/{cn['id']}")["status"] == "paid"
    integrity(us)


def test_us_general_credit_applied_manually(us):
    c = customer(us, country="US", state="CA")
    cn = us.ok("post", "/credit-notes?post=true", {"contact_id": c, "issue_date": "2026-03-01",
                                                    "lines": [{"description": "goodwill credit", "unit_price": "30"}]})
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-03-02",
                                                 "lines": [{"description": "x", "unit_price": "100"}]})
    integrity(us)
    r = us.post(f"/credit-notes/{cn['id']}/apply", {"target_id": inv["id"], "amount": "40"})
    assert r.status_code == 400
    us.ok("post", f"/credit-notes/{cn['id']}/apply", {"target_id": inv["id"], "amount": "30"})
    assert D(us.ok("get", f"/invoices/{inv['id']}")["amount_due"]) == 70
    integrity(us)


def test_foreign_currency_credit_note_uses_invoice_rate(india):
    c = customer(india, "US Client", "US", "NY")
    inv = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-06-01", "exchange_rate": "85",
                                                    "lines": [{"description": "dev", "unit_price": "1000"}]})
    cn = india.ok("post", "/credit-notes?post=true", {"contact_id": c, "issue_date": "2026-06-15", "original_id": inv["id"],
                                                       "lines": [{"description": "discount", "unit_price": "100"}]})
    assert cn["currency"] == "USD" and D(cn["exchange_rate"]) == 85 and D(cn["total_base"]) == 8500
    india.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-06-20", "amount": "900", "exchange_rate": "86"})
    assert D(india.account("fx_gain_loss")["balance"]) == -900  # gain of 1 INR/USD on 900 USD
    integrity(india)


def test_debit_note_against_bill(india):
    v, g = vendor(india, tax_id=GSTIN_V), gst(india, 18)
    bill = india.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-05-01",
                    "lines": [{"description": "Raw material", "unit_price": "10000", "tax_rate_id": g}]})
    dn = india.ok("post", "/debit-notes?post=true", {"contact_id": v, "issue_date": "2026-05-03", "original_id": bill["id"],
                  "lines": [{"description": "Damaged goods returned", "unit_price": "1000", "tax_rate_id": g}]})
    assert dn["number"] == "DN-00001" and dn["status"] == "paid"
    assert D(india.ok("get", f"/bills/{bill['id']}")["amount_due"]) == 11800 - 1180
    assert D(india.account("input_cgst")["balance"]) == 900 - 90
    integrity(india)


# ---------------------------------------------------------------- quotes
def test_quote_lifecycle_and_conversion(us):
    c = customer(us, country="US", state="CA", email="buyer@example.com")
    q = us.ok("post", "/quotes", {"contact_id": c, "issue_date": "2026-04-01", "due_date": "2026-04-30",
                                  "lines": [{"description": "Website", "unit_price": "3000"}]})
    assert q["number"] == "QT-00001" and q["status"] == "draft" and q["journal_entry_id"] is None
    assert us.post(f"/quotes/{q['id']}/post").status_code in (404, 405)
    sent = us.ok("post", f"/quotes/{q['id']}/email", {})
    assert sent["sent_to"] == "buyer@example.com"
    assert us.ok("get", f"/quotes/{q['id']}")["status"] == "sent"
    us.ok("post", f"/quotes/{q['id']}/status", {"status": "accepted"})
    inv = us.ok("post", f"/quotes/{q['id']}/convert", params={"issue_date": "2026-04-05"})
    assert inv["status"] == "draft" and inv["reference"] == "QT-00001" and D(inv["total"]) == 3000
    assert us.ok("get", f"/quotes/{q['id']}")["converted_to_id"] == inv["id"]
    assert us.post(f"/quotes/{q['id']}/convert").status_code == 400
    assert D(us.account("ar")["balance"]) == 0  # quotes never touch the ledger


# ---------------------------------------------------------------- recurring
def test_occurrence_dates_clamp_month_end():
    s = date(2026, 1, 31)
    assert [recurring.occurrence_date(s, "month", 1, n) for n in range(4)] == [
        date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]
    assert recurring.occurrence_date(date(2024, 2, 29), "year", 1, 1) == date(2025, 2, 28)
    assert recurring.occurrence_date(s, "quarter", 1, 1) == date(2026, 4, 30)


def test_recurring_invoices_catch_up_and_stop(us):
    c = customer(us, country="US", state="CA")
    r = us.post("/recurring", {"name": "bad", "contact_id": c, "frequency": "month", "start_date": "2026-01-15",
                               "lines": [{"description": "x", "unit_price": "10", "account_id": us.account("bank")["id"]}]})
    assert r.status_code == 400  # template validated up front
    sched = us.ok("post", "/recurring", {"name": "Retainer", "contact_id": c, "frequency": "month",
                  "start_date": "2026-01-31", "end_date": "2026-04-30", "auto_approve": True,
                  "lines": [{"description": "Monthly retainer", "unit_price": "1000"}]})
    db = SessionLocal()
    try:
        created = recurring.run_due(db, date(2026, 3, 15))
        assert len(created) == 2
        again = recurring.run_due(db, date(2026, 3, 15))
        assert again == []  # idempotent
        recurring.run_due(db, date(2026, 12, 31))
    finally:
        db.close()
    invs = us.ok("get", "/invoices")
    assert sorted(i["issue_date"] for i in invs) == ["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30"]
    assert all(i["status"] == "open" and i["recurring_id"] == sched["id"] for i in invs)
    s = us.ok("get", "/recurring")[0]
    assert s["occurrences"] == 4 and s["active"] is False
    integrity(us)


# ---------------------------------------------------------------- round-off & TDS
def test_round_off(india):
    c, g = customer(india), gst(india, 18)
    inv = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-05-01", "round_off": True,
                   "lines": [{"description": "x", "unit_price": "1000.34", "tax_rate_id": g}]})
    # 1000.34 + 180.06 GST = 1180.40 -> 1180.00
    assert D(inv["round_off"]) == D("-0.40") and D(inv["total"]) == 1180
    assert D(india.account("round_off")["balance"]) == D("0.40")
    integrity(india)


def test_tds_on_vendor_bill(india):
    v, g = vendor(india, "CA firm", tax_id=GSTIN_V), gst(india, 18)
    bill = india.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-05-01",
                    "tds_section": "194J", "tds_rate": "10",
                    "lines": [{"description": "Audit fees", "unit_price": "50000", "tax_rate_id": g}]})
    assert D(bill["total"]) == 59000 and D(bill["tds_amount"]) == 5000 and D(bill["amount_due"]) == 54000
    assert D(india.account("ap")["balance"]) == 54000
    assert D(india.account("tds_payable")["balance"]) == 5000
    india.ok("post", f"/bills/{bill['id']}/payments", {"date": "2026-05-10", "amount": "54000"})
    assert india.ok("get", f"/bills/{bill['id']}")["status"] == "paid"
    integrity(india)


def test_tds_deducted_by_customer(india):
    c, g = customer(india), gst(india, 18)
    inv = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-05-01",
                   "lines": [{"description": "Consulting", "unit_price": "10000", "tax_rate_id": g}]})
    india.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-05-20", "amount": "10800", "tds_amount": "1000"})
    assert india.ok("get", f"/invoices/{inv['id']}")["status"] == "paid"
    assert D(india.account("tds_receivable")["balance"]) == 1000
    assert D(india.account("bank")["balance"]) == 10800
    integrity(india)


# ---------------------------------------------------------------- items & inventory
def test_item_defaults_fill_invoice_lines(india):
    g = gst(india, 5)
    item = india.ok("post", "/items", {"name": "Tea 1kg", "kind": "non_inventory", "sale_price": "400",
                                       "hsn_sac": "0902", "unit": "KGS", "tax_rate_id": g})
    inv = india.ok("post", "/invoices", {"contact_id": customer(india), "issue_date": "2026-05-01",
                                         "lines": [{"item_id": item["id"], "quantity": "3"}]})
    ln = inv["lines"][0]
    assert (ln["description"], ln["hsn_sac"], ln["unit"], D(ln["unit_price"]), ln["tax_rate_id"]) == ("Tea 1kg", "0902", "KGS", 400, g)
    assert D(inv["total"]) == 1260


def test_inventory_weighted_average_cost(us):
    v, c = vendor(us, country="US", state="CA"), customer(us, country="US", state="CA")
    item = us.ok("post", "/items", {"name": "Chair", "kind": "inventory", "sale_price": "200", "purchase_price": "100"})
    b1 = us.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-01-05",
               "lines": [{"item_id": item["id"], "quantity": "10", "unit_price": "100"}]})
    us.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-01-06",
          "lines": [{"item_id": item["id"], "quantity": "10", "unit_price": "130"}]})
    it = us.ok("get", f"/items/{item['id']}")
    assert D(it["qty_on_hand"]) == 20 and D(it["stock_value"]) == 2300  # average 115
    r = us.post("/invoices?post=true", {"contact_id": c, "issue_date": "2026-01-10",
                                        "lines": [{"item_id": item["id"], "quantity": "25"}]})
    assert r.status_code == 400 and "Not enough stock" in r.json()["detail"]
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-01-10",
                                                 "lines": [{"item_id": item["id"], "quantity": "5"}]})
    assert D(inv["total"]) == 1000
    assert D(us.account("cogs")["balance"]) == 575
    assert D(us.ok("get", f"/items/{item['id']}")["stock_value"]) == 1725
    integrity(us)
    # customer returns 1 chair -> back into stock at average cost
    us.ok("post", "/credit-notes?post=true", {"contact_id": c, "issue_date": "2026-01-12", "original_id": inv["id"],
          "lines": [{"item_id": item["id"], "quantity": "1"}]})
    it = us.ok("get", f"/items/{item['id']}")
    assert D(it["qty_on_hand"]) == 16 and D(it["stock_value"]) == 1840
    # return 2 chairs to the vendor at their price of 130: stock leaves at average 115, 15 each to cost of sales
    us.ok("post", "/debit-notes?post=true", {"contact_id": v, "issue_date": "2026-01-13", "original_id": b1["id"],
          "lines": [{"item_id": item["id"], "quantity": "2", "unit_price": "130"}]})
    it = us.ok("get", f"/items/{item['id']}")
    assert D(it["qty_on_hand"]) == 14 and D(it["stock_value"]) == 1610
    integrity(us)
    # stock count: one chair missing
    us.ok("post", f"/items/{item['id']}/adjust", {"date": "2026-01-31", "qty_change": "-1", "reason": "count"})
    assert D(us.account("inventory_adjustment")["balance"]) == 115
    integrity(us)
    # a purchase whose stock has been sold cannot be voided
    assert us.post(f"/bills/{b1['id']}/void").status_code == 400
    mv = us.ok("get", f"/items/{item['id']}/movements")
    assert D(mv[-1]["balance_qty"]) == 13


def test_opening_stock_and_void_restores(us):
    c = customer(us, country="US", state="CA")
    item = us.ok("post", "/items", {"name": "Lamp", "kind": "inventory", "sale_price": "50"})
    us.ok("post", f"/items/{item['id']}/adjust", {"date": "2026-01-01", "qty_change": "8", "unit_cost": "20",
                                                  "account_id": us.account("owner_equity")["id"], "reason": "opening stock"})
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-01-05",
                                                 "lines": [{"item_id": item["id"], "quantity": "3"}]})
    assert D(us.ok("get", f"/items/{item['id']}")["qty_on_hand"]) == 5
    us.ok("post", f"/invoices/{inv['id']}/void")
    it = us.ok("get", f"/items/{item['id']}")
    assert D(it["qty_on_hand"]) == 8 and D(it["stock_value"]) == 160
    integrity(us)


def test_missing_system_account_is_adopted(us):
    """Businesses created before inventory support get the account on first use."""
    from app.models import Account
    db = SessionLocal()
    acct = db.query(Account).filter_by(org_id=us.org, system_key="inventory").one()
    acct.system_key = None
    db.commit()
    db.close()
    item = us.ok("post", "/items", {"name": "Box", "kind": "inventory"})
    us.ok("post", "/bills?post=true", {"contact_id": vendor(us, country="US", state="CA"), "issue_date": "2026-01-05",
          "lines": [{"item_id": item["id"], "quantity": "1", "unit_price": "10"}]})
    assert us.account("inventory")["code"] == "1200"
    integrity(us)


@pytest.mark.parametrize("path", ["invoices", "bills", "credit-notes", "debit-notes", "quotes"])
def test_all_document_lists_work(us, path):
    assert us.ok("get", f"/{path}") == []


def test_opening_stock_to_equity_not_profit(us):
    item = us.ok("post", "/items", {"name": "Widget", "kind": "inventory", "sale_price": "20"})
    equity = us.account("owner_equity")
    us.ok("post", f"/items/{item['id']}/adjust", {"date": "2026-01-01", "qty_change": "10", "unit_cost": "5",
                                                   "account_id": equity["id"], "reason": "Opening stock"})
    assert D(us.account("owner_equity")["balance"]) == 50  # shown as a positive credit balance
    assert D(us.ok("get", "/reports/profit-loss", params={"start": "2026-01-01", "end": "2026-12-31"})["net_profit"]) == 0
    r = us.post(f"/items/{item['id']}/adjust", json={"date": "2026-01-02", "qty_change": "1", "unit_cost": "5",
                                                     "account_id": us.account("ar")["id"]})
    assert r.status_code == 400
    integrity(us)
