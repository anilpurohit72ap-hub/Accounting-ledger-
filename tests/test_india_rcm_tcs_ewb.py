"""GST reverse charge, TCS and e-way bills (India)."""
from decimal import Decimal

from tests.test_documents_v2 import GSTIN_V, customer, gst, integrity, vendor


def D(x):
    return Decimal(str(x))


def bal(api, key):
    return D(api.account(key)["balance"])


def test_reverse_charge_bill_from_unregistered_vendor(india):
    v = vendor(india, "City Advocates")  # no GSTIN: normally no credit, but reverse charge is paid by us
    g = gst(india, 18)
    bill = india.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-06-10", "reverse_charge": True,
                                                  "lines": [{"description": "Legal fees", "unit_price": "10000", "tax_rate_id": g}]})
    assert bill["reverse_charge"] and D(bill["total"]) == 10000 and D(bill["tax_total"]) == 1800
    assert D(bill["amount_due"]) == 10000  # the vendor is paid without GST
    assert bal(india, "input_cgst") == 900 and bal(india, "input_sgst") == 900
    assert bal(india, "rcm_payable") == 1800
    # without reverse charge the same bill is refused (no GSTIN, no credit)
    r = india.post("/bills", json={"contact_id": v, "issue_date": "2026-06-10",
                                   "lines": [{"description": "x", "unit_price": "100", "tax_rate_id": g}]})
    assert r.status_code == 400
    # a debit note follows the original's reverse charge treatment
    dn = india.ok("post", "/debit-notes?post=true", {"contact_id": v, "issue_date": "2026-06-12", "original_id": bill["id"],
                                                      "lines": [{"description": "Fee reduced", "unit_price": "1000", "tax_rate_id": g}]})
    assert dn["reverse_charge"] and D(dn["total"]) == 1000
    assert bal(india, "rcm_payable") == 1620
    integrity(india)


def test_gstr3b_reverse_charge_is_paid_in_cash(india):
    c = customer(india, "Buyer", tax_id="27AABCU9603R1ZM")
    v = vendor(india, "Transporter")
    g = gst(india, 18)
    india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-06-05",
                                              "lines": [{"description": "Goods", "unit_price": "100000", "tax_rate_id": g}]})
    india.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-06-06", "reverse_charge": True,
                                           "lines": [{"description": "Freight (GTA)", "unit_price": "10000", "tax_rate_id": g}]})
    r = india.ok("get", "/reports/gstr3b", params={"period": "2026-06"})
    d31 = r["3.1(d) inward supplies liable to reverse charge"]
    assert D(d31["txval"]) == 10000 and D(d31["cgst"]) == 900 and D(d31["sgst"]) == 900
    assert D(r["4(A)(3) ITC on reverse-charge supplies"]["cgst"]) == 900
    # 9000 forward CGST less 900 credit = 8100, plus 900 reverse charge paid in cash
    assert D(r["cash_payable"]["cgst"]) == 9000 and D(r["cash_payable"]["sgst"]) == 9000
    assert D(r["tax_liability"]["cgst"]) == 9900


def test_reverse_charge_sale(india):
    c = customer(india, "Registered Buyer", tax_id="27AABCU9603R1ZM")
    g = gst(india, 18)
    inv = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-07-01", "reverse_charge": True,
                                                    "lines": [{"description": "Goods transport", "hsn_sac": "996511",
                                                               "unit_price": "5000", "tax_rate_id": g}]})
    assert D(inv["total"]) == 5000 and D(inv["tax_total"]) == 900
    assert bal(india, "output_cgst") == 0  # the customer pays this tax
    r1 = india.ok("get", "/reports/gstr1", params={"period": "2026-07"})
    assert r1["b2b"][0]["inv"][0]["rchrg"] == "Y"
    r3 = india.ok("get", "/reports/gstr3b", params={"period": "2026-07"})
    assert D(r3["tax_liability"]["cgst"]) == 0
    assert D(r3["outward supplies where the recipient pays (reverse charge)"]["txval"]) == 5000
    integrity(india)


def test_tcs_on_sale_and_purchase(india):
    c = customer(india, "Car Buyer", tax_id="27AABCU9603R1ZM")
    g = gst(india, 18)
    inv = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-08-01", "tcs_section": "206C(1F)",
                                                    "tcs_rate": "1", "lines": [{"description": "Car", "unit_price": "1000000", "tax_rate_id": g}]})
    assert D(inv["tcs_amount"]) == 11800 and D(inv["total"]) == 1191800  # 1% of 11,80,000 including GST
    assert bal(india, "tcs_payable") == 11800
    v = vendor(india, "Scrap Dealer", tax_id=GSTIN_V)
    bill = india.ok("post", "/bills?post=true", {"contact_id": v, "issue_date": "2026-08-02", "tcs_section": "206C(1)-scrap",
                                                  "tcs_rate": "1", "lines": [{"description": "Scrap", "unit_price": "50000"}]})
    assert D(bill["tcs_amount"]) == 500 and D(bill["amount_due"]) == 50500
    assert bal(india, "tcs_receivable") == 500
    r = india.ok("get", "/reports/tcs", params={"start": "2026-08-01", "end": "2026-08-31"})
    assert D(r["total_collected"]) == 11800 and r["collected"][0]["pan"] == "AABCU9603R"
    assert D(r["collected"][0]["amount"]) == 1180000 and D(r["total_paid"]) == 500
    r = india.post("/credit-notes", json={"contact_id": c, "issue_date": "2026-08-03", "original_id": inv["id"], "tcs_rate": "1",
                                          "lines": [{"description": "x", "unit_price": "10"}]})
    assert r.status_code == 400
    integrity(india)


def test_gst_tcs_deducted_by_marketplace(india):
    c = customer(india, "Marketplace", tax_id="27AABCU9603R1ZM")
    inv = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-08-01",
                                                    "lines": [{"description": "Sales via marketplace", "unit_price": "1000"}]})
    p = india.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-08-10", "amount": "995", "tcs_amount": "5"})
    assert india.ok("get", f"/invoices/{inv['id']}")["status"] == "paid"
    assert bal(india, "gst_tcs_receivable") == 5
    assert D(india.ok("get", "/reports/tcs", params={"start": "2026-08-01", "end": "2026-08-31"})["total_gst_tcs"]) == 5
    india.ok("post", f"/payments/{p['id']}/void")
    after = india.ok("get", f"/invoices/{inv['id']}")
    assert after["status"] == "open" and D(after["amount_due"]) == 1000 and bal(india, "gst_tcs_receivable") == 0
    integrity(india)


def test_eway_bill(india):
    india.ok("patch", "", {"address": "Plot 4, MIDC", "city": "Pune", "postal_code": "411019"})
    c = customer(india, "Nashik Retail", tax_id="27AABCU9603R1ZM", address="Main Road", city="Nashik", postal_code="422001")
    g = gst(india, 18)
    inv = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-09-01", "lines": [
        {"description": "Monitors", "hsn_sac": "8528", "quantity": "5", "unit": "NOS", "unit_price": "12000", "tax_rate_id": g},
        {"description": "Installation", "hsn_sac": "998713", "unit_price": "2000", "tax_rate_id": g}]})
    reg = india.ok("get", "/reports/ewaybill", params={"start": "2026-09-01", "end": "2026-09-30"})
    assert reg["rows"][0]["needed"] and reg["rows"][0]["status"] == "details missing"
    assert india.get(f"/invoices/{inv['id']}/ewaybill").status_code == 400
    bad = india.c.put(india.url(f"/invoices/{inv['id']}/transport"), headers=india.h, json={"distance_km": 210, "vehicle_no": "12"})
    assert bad.status_code == 400
    india.ok("put", f"/invoices/{inv['id']}/transport", {"mode": "road", "distance_km": 210, "vehicle_no": "mh 12 ab 1234"})
    j = india.ok("get", f"/invoices/{inv['id']}/ewaybill")
    b = j["billLists"][0]
    assert b["vehicleNo"] == "MH12AB1234" and b["transDistance"] == "210" and b["toPincode"] == 422001
    assert b["totalValue"] == 62000 and b["cgstValue"] == 5580 and b["totInvValue"] == 73160
    assert b["itemList"][0]["hsnCode"] == 8528 and b["itemList"][0]["cgstRate"] == 9
    e = india.ok("get", f"/invoices/{inv['id']}/einvoice")
    assert e["EwbDtls"]["Distance"] == 210 and e["TranDtls"]["RegRev"] == "N"
    india.ok("put", f"/invoices/{inv['id']}/transport", {"distance_km": 210, "vehicle_no": "MH12AB1234", "ewb_no": "331000123456"})
    reg = india.ok("get", "/reports/ewaybill", params={"start": "2026-09-01", "end": "2026-09-30"})
    assert reg["rows"][0]["status"] == "generated"
    # small consignments and services do not need one
    small = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-09-02", "lines": [
        {"description": "Cable", "hsn_sac": "8544", "unit_price": "500", "tax_rate_id": g}]})
    svc = india.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-09-03", "lines": [
        {"description": "Consulting", "hsn_sac": "998311", "unit_price": "90000", "tax_rate_id": g}]})
    rows = {r["document_id"]: r for r in india.ok("get", "/reports/ewaybill", params={"start": "2026-09-01", "end": "2026-09-30"})["rows"]}
    assert rows[small["id"]]["status"] == "not required" and svc["id"] not in rows
    assert india.get(f"/invoices/{svc['id']}/ewaybill").status_code == 400
    assert india.get("/reports/ewaybill-json", params={"ids": f"{inv['id']},{small['id']}"}).status_code == 400
    bulk = india.ok("get", "/reports/ewaybill-json", params={"ids": str(inv["id"])})
    assert [x["docNo"] for x in bulk["billLists"]] == [inv["number"]]
