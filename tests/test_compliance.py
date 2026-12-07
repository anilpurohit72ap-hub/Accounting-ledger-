from decimal import Decimal

from tests.test_documents_v2 import customer, gst, integrity, vendor

D = lambda x: Decimal(str(x))  # noqa: E731
GSTIN_C = "27AABCU9603R1ZM"
GSTIN_V = "27AAACR5055K1Z5"


def _setup_gst_month(india):
    g18, g5 = gst(india, 18), gst(india, 5)
    b2b = customer(india, "Pune Traders", tax_id=GSTIN_C, address="1 MG Road", city="Pune", postal_code="411001")
    b2c_local = customer(india, "Walk-in")
    b2c_far = customer(india, "Delhi Retail", state="07")
    export = customer(india, "US Client", "US", "NY")
    v = vendor(india, tax_id=GSTIN_V)
    inv = india.ok("post", "/invoices?post=true", {"contact_id": b2b, "issue_date": "2026-05-02", "lines": [
        {"description": "Software", "hsn_sac": "998314", "unit_price": "10000", "tax_rate_id": g18},
        {"description": "Books", "hsn_sac": "4901", "quantity": "2", "unit": "NOS", "unit_price": "500", "tax_rate_id": g5}]})
    india.ok("post", "/invoices?post=true", {"contact_id": b2c_local, "issue_date": "2026-05-03", "lines": [
        {"description": "Service", "hsn_sac": "998314", "unit_price": "1000", "tax_rate_id": g18}]})
    india.ok("post", "/invoices?post=true", {"contact_id": b2c_far, "issue_date": "2026-05-04", "lines": [
        {"description": "Big order", "hsn_sac": "998314", "unit_price": "200000", "tax_rate_id": g18}]})
    india.ok("post", "/invoices?post=true", {"contact_id": export, "issue_date": "2026-05-05", "exchange_rate": "85",
                                             "lines": [{"description": "Export", "hsn_sac": "998314", "unit_price": "100"}]})
    india.ok("post", "/credit-notes?post=true", {"contact_id": b2b, "issue_date": "2026-05-20", "original_id": inv["id"],
             "lines": [{"description": "Discount", "hsn_sac": "998314", "unit_price": "1000", "tax_rate_id": g18}]})
    india.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-05-06", "lines": [
        {"description": "Rent", "unit_price": "20000", "tax_rate_id": g18}]})
    return inv


def test_gstr1_sections(india):
    _setup_gst_month(india)
    r = india.ok("get", "/reports/gstr1", params={"period": "2026-05"})
    assert r["gstin"] == "27AAPFU0939F1ZV" and r["fp"] == "052026"
    b2b = r["b2b"][0]
    assert b2b["ctin"] == GSTIN_C
    itms = {i["itm_det"]["rt"]: i["itm_det"] for i in b2b["inv"][0]["itms"]}
    assert itms[18.0] == {"rt": 18.0, "txval": 10000.0, "iamt": 0.0, "camt": 900.0, "samt": 900.0, "csamt": 0}
    assert itms[5.0]["txval"] == 1000.0 and itms[5.0]["camt"] == 25.0
    assert r["b2cl"][0]["pos"] == "07" and r["b2cl"][0]["inv"][0]["val"] == 236000.0  # inter-state > 1 lakh
    assert r["b2cs"] == [{"sply_ty": "INTRA", "pos": "27", "typ": "OE", "rt": 18.0, "txval": 1000.0,
                          "iamt": 0.0, "camt": 90.0, "samt": 90.0, "csamt": 0}]
    assert r["exp"][0]["exp_typ"] == "WOPAY" and r["exp"][0]["inv"][0]["val"] == 8500.0
    note = r["cdnr"][0]["nt"][0]
    assert note["ntty"] == "C" and note["inum"] == b2b["inv"][0]["inum"] and note["itms"][0]["itm_det"]["camt"] == 90.0
    hsn = {(h["hsn_sc"], h["user_desc"]): h for h in r["hsn"]["data"]}
    assert hsn[("998314", "B2B")]["txval"] == 9000.0  # 10000 invoiced - 1000 credited
    assert hsn[("4901", "B2B")]["qty"] == 2.0 and hsn[("4901", "B2B")]["uqc"] == "NOS"


def test_gstr3b_and_setoff_order(india):
    _setup_gst_month(india)
    r = india.ok("get", "/reports/gstr3b", params={"period": "2026-05"})
    a = r["3.1(a) outward taxable supplies"]
    # CGST: 900 + 25 + 90 - 90 (credit note) = 925; IGST: 36000 on the Delhi order
    assert D(a["cgst"]) == 925 and D(a["sgst"]) == 925 and D(a["igst"]) == 36000
    assert D(r["3.1(b) zero-rated (exports)"]["txval"]) == 8500
    assert D(r["4(A)(5) eligible ITC"]["cgst"]) == 1800
    # CGST credit 1800 covers CGST 925, the remaining 875 goes to IGST; same for SGST
    assert D(r["cash_payable"]["cgst"]) == 0 and D(r["cash_payable"]["sgst"]) == 0
    assert D(r["cash_payable"]["igst"]) == 36000 - 875 - 875
    integrity(india)


def test_einvoice_payload(india):
    india.ok("patch", "", {"address": "Baner Road", "city": "Pune", "postal_code": "411045", "email": "a@b.in"})
    inv = _setup_gst_month(india)
    e = india.ok("get", f"/invoices/{inv['id']}/einvoice")
    assert e["Version"] == "1.1" and e["TranDtls"]["SupTyp"] == "B2B"
    assert e["SellerDtls"]["Gstin"] == "27AAPFU0939F1ZV" and e["SellerDtls"]["Pin"] == 411045
    assert e["BuyerDtls"]["Gstin"] == GSTIN_C and e["BuyerDtls"]["Pos"] == "27"
    assert e["ItemList"][0]["GstRt"] == 18.0 and e["ItemList"][0]["IsServc"] == "Y"
    assert e["ValDtls"]["TotInvVal"] == 12850.0  # 11800 + 1050
    walkin = india.ok("get", "/invoices", params={"status": "open"})
    b2c = next(i for i in walkin if i["contact"]["name"] == "Walk-in")
    assert india.get(f"/invoices/{b2c['id']}/einvoice").status_code == 400


def test_1099_report(us):
    v1 = vendor(us, "Jane Designer", "US", "CA", tax_id="12-3456789", is_1099=True)
    v2 = vendor(us, "Card Vendor", "US", "CA", is_1099=True)
    v3 = vendor(us, "Office Depot", "US", "CA")
    for v, amt, method in ((v1, "2500", "ACH"), (v2, "3000", "Card"), (v3, "5000", "ACH")):
        b = us.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-03-01",
                                               "lines": [{"description": "x", "unit_price": amt}]})
        us.ok("post", f"/bills/{b['id']}/payments", {"date": "2026-03-05", "amount": amt, "method": method})
    r = us.ok("get", "/reports/1099", params={"year": 2026})
    assert D(r["threshold"]) == 2000
    assert [(x["name"], D(x["total_paid"]), x["file_1099_nec"]) for x in r["rows"]] == [("Jane Designer", 2500, True)]


def test_cash_flow_balances(us):
    bank, eq = us.account("bank")["id"], us.account("owner_equity")["id"]
    equip = us.account_by_code("1500")["id"]
    us.ok("post", "/journals", {"date": "2026-01-02", "lines": [{"account_id": bank, "debit": "10000"},
                                                                {"account_id": eq, "credit": "10000"}]})
    us.ok("post", "/journals", {"date": "2026-01-03", "lines": [{"account_id": equip, "debit": "3000"},
                                                                {"account_id": bank, "credit": "3000"}]})
    c = customer(us, country="US", state="CA")
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-02-01",
                                                 "lines": [{"description": "x", "unit_price": "2000"}]})
    us.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-02-10", "amount": "1500"})
    cf = us.ok("get", "/reports/cash-flow", params={"start": "2026-01-01", "end": "2026-12-31"})
    assert cf["balanced"]
    assert D(cf["net_profit"]) == 2000 and D(cf["net_cash_from_operating"]) == 1500  # 500 still receivable
    assert D(cf["net_cash_from_investing"]) == -3000 and D(cf["net_cash_from_financing"]) == 10000
    assert D(cf["net_change_in_cash"]) == 8500


def test_year_end_close(india):
    c = customer(india)
    india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-02-01",
                                             "lines": [{"description": "x", "unit_price": "5000"}]})
    assert india.post("/year-end-close", params={"fy_end": "2026-02-28"}).status_code == 400  # not a year end
    je = india.ok("post", "/year-end-close", params={"fy_end": "2026-03-31"})
    assert je["source_type"] == "year_end"
    assert india.ok("get", "")["lock_date"] == "2026-03-31"
    assert india.post("/year-end-close", params={"fy_end": "2026-03-31"}).status_code == 400
    # the closed year's P&L is still reported; the profit now sits in retained earnings
    pl = india.ok("get", "/reports/profit-loss", params={"start": "2025-04-01", "end": "2026-03-31"})
    assert D(pl["net_profit"]) == 5000
    assert D(india.account("retained_earnings")["balance"]) == 5000
    bs = india.ok("get", "/reports/balance-sheet", params={"as_of": "2026-06-30"})
    assert bs["balanced"] and not any("prior years" in r["name"] for r in bs["equity"])
    integrity(india)
