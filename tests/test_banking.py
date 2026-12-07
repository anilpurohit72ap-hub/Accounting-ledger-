from datetime import date
from decimal import Decimal

from app.services.banking import parse_amount, parse_csv, parse_date


def D(x):
    return Decimal(str(x))


INDIAN_CSV = """Account Statement for A/c 50100XXXX1234
Statement From : 01/05/2026 To : 31/05/2026

Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
02/05/26,NEFT CR-PUNE TRADERS-INV1,N123456,02/05/26,,"11,800.00","1,11,800.00"
05/05/26,UPI/ZOMATO/TEAM LUNCH,UPI789,05/05/26,"1,250.00",,"1,10,550.00"
05/05/26,UPI/ZOMATO/TEAM LUNCH,UPI790,05/05/26,"1,250.00",,"1,09,300.00"
31/05/26,BANK CHARGES GST,,31/05/26,118.00,,"1,09,182.00"
Closing balance,,,,,,"1,09,182.00"
"""

US_CSV = """Date,Description,Amount,Balance
12/01/2026,STRIPE TRANSFER,408.24,1408.24
12/03/2026,AWS EMEA,-52.10,1356.14
12/15/2026,MONTHLY SERVICE FEE,-15.00,1341.14
"""

OFX = """OFXHEADER:100
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261205120000<TRNAMT>-19.99<FITID>A1<NAME>GITHUB<MEMO>subscription</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261206<TRNAMT>250.00<FITID>A2<NAME>CLIENT DEPOSIT</STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""


def test_parsers():
    assert parse_amount("1,23,456.50") == D("123456.50")
    assert parse_amount("(99.00)") == D("-99.00")
    assert parse_amount("250.00 Dr") == D("-250.00")
    assert parse_amount("1000 CR") == D("1000")
    assert parse_amount("") is None
    assert parse_date("02/05/26", "IN") == date(2026, 5, 2)
    assert parse_date("12/03/2026", "US") == date(2026, 12, 3)
    assert parse_date("07-Dec-2026", "IN") == date(2026, 12, 7)
    rows = parse_csv(INDIAN_CSV, "IN")
    assert [r["amount"] for r in rows] == [D("11800.00"), D("-1250.00"), D("-1250.00"), D("-118.00")]
    assert rows[0]["reference"] == "N123456"


def test_import_dedupes_and_keeps_identical_rows(india):
    bank = india.account("bank")["id"]
    r = india.ok("post", "/bank/import", {"account_id": bank, "content": INDIAN_CSV})
    assert r == {**r, "imported": 4, "duplicates_skipped": 0}
    r = india.ok("post", "/bank/import", {"account_id": bank, "content": INDIAN_CSV})
    assert r["imported"] == 0 and r["duplicates_skipped"] == 4
    assert len(india.ok("get", "/bank/lines", params={"account_id": bank})) == 4
    r = india.post("/bank/import", {"account_id": india.account("ar")["id"], "content": INDIAN_CSV})
    assert r.status_code == 400  # only bank accounts


def test_full_reconciliation_flow(us):
    bank = us.account("bank")["id"]
    fees = us.account_by_code("6100")["id"]
    software = us.account_by_code("6900")["id"]
    cust = us.ok("post", "/contacts", {"kind": "customer", "name": "Acme", "country": "US", "state_code": "CA"})["id"]
    inv = us.ok("post", "/invoices?post=true", {"contact_id": cust, "issue_date": "2026-11-20",
                                                 "lines": [{"description": "x", "unit_price": "408.24"}]})
    # a cheque written in the books that the bank has not cleared yet
    us.ok("post", "/journals", {"date": "2026-12-20", "memo": "Cheque 1001", "lines": [
        {"account_id": software, "debit": "100"}, {"account_id": bank, "credit": "100"}]})
    us.ok("post", "/bank/rules", {"name": "Bank fees", "match_text": "service fee", "direction": "out", "account_id": fees})
    us.ok("post", "/bank/import", {"account_id": bank, "content": US_CSV})
    lines = {ln["description"]: ln for ln in us.ok("get", "/bank/lines", params={"account_id": bank})}

    # the deposit suggests the open invoice of the same amount
    sug = us.ok("get", f"/bank/lines/{lines['STRIPE TRANSFER']['id']}/suggestions")
    assert [d["number"] for d in sug["documents"]] == [inv["number"]]
    us.ok("post", f"/bank/lines/{lines['STRIPE TRANSFER']['id']}/pay", {"document_id": inv["id"]})
    assert us.ok("get", f"/invoices/{inv['id']}")["status"] == "paid"

    # the rule books the fee; the AWS charge is booked by hand
    auto = us.ok("post", "/bank/auto-reconcile", params={"account_id": bank})
    assert auto == {"matched": 0, "created_from_rules": 1, "remaining": 1}
    us.ok("post", f"/bank/lines/{lines['AWS EMEA']['id']}/create", {"account_id": software})
    assert D(us.account_by_code("6100")["balance"]) == 15

    rec = us.ok("get", "/reports/bank-reconciliation",
                params={"account_id": bank, "as_of": "2026-12-31", "statement_balance": "341.14"})
    # books: +408.24 -100 -52.10 -15 = 241.14; the uncleared cheque explains the 100 difference
    assert D(rec["book_balance"]) == D("241.14") and D(rec["uncleared_total"]) == -100
    assert rec["reconciled"] is True and D(rec["difference"]) == 0


def test_match_and_void_releases_match(us):
    bank, eq = us.account("bank")["id"], us.account("owner_equity")["id"]
    je = us.ok("post", "/journals", {"date": "2026-12-05", "memo": "GitHub", "lines": [
        {"account_id": us.account_by_code("6900")["id"], "debit": "19.99"}, {"account_id": bank, "credit": "19.99"}]})
    us.ok("post", "/bank/import", {"account_id": bank, "format": "ofx", "content": OFX})
    gh = next(ln for ln in us.ok("get", "/bank/lines", params={"account_id": bank}) if ln["description"].startswith("GITHUB"))
    sug = us.ok("get", f"/bank/lines/{gh['id']}/suggestions")
    assert len(sug["entries"]) == 1 and sug["entries"][0]["number"] == je["number"]
    auto = us.ok("post", "/bank/auto-reconcile", params={"account_id": bank})
    assert auto["matched"] == 1
    # cannot match the same ledger line twice
    dep = next(ln for ln in us.ok("get", "/bank/lines", params={"account_id": bank}) if ln["amount"] == "250.00")
    assert us.post(f"/bank/lines/{dep['id']}/match", {"journal_line_id": sug["entries"][0]["journal_line_id"]}).status_code == 400
    us.ok("post", f"/bank/lines/{dep['id']}/create", {"account_id": eq})
    # reversing the journal entry frees the statement line again
    us.ok("post", f"/journals/{je['id']}/reverse")
    gh = us.ok("get", "/bank/lines", params={"account_id": bank, "status": "unmatched"})
    assert [ln["description"] for ln in gh] == ["GITHUB subscription"]
    us.ok("post", f"/bank/lines/{gh[0]['id']}/exclude")
    assert us.ok("get", "/bank/lines", params={"account_id": bank, "status": "unmatched"}) == []


def test_part_payment_from_statement_line(us):
    c = us.ok("post", "/contacts", {"kind": "customer", "name": "Acme Corp", "country": "US", "state_code": "CA"})["id"]
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-03-01",
                                                 "lines": [{"description": "Work", "unit_price": "1000"}]})
    other = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-03-02",
                                                   "lines": [{"description": "Small job", "unit_price": "100"}]})
    bank = us.account("bank")["id"]
    us.ok("post", "/bank/import", {"account_id": bank, "content": "Date,Description,Amount\n03/10/2026,ACME CORP PMT,400\n"})
    line = us.ok("get", "/bank/lines", params={"account_id": bank})[0]
    s = us.ok("get", f"/bank/lines/{line['id']}/suggestions")
    ids = [d["document_id"] for d in s["documents"]]
    assert ids == [inv["id"]] and not s["documents"][0]["exact"]  # the 100 invoice is too small to take 400
    us.ok("post", f"/bank/lines/{line['id']}/pay", {"document_id": inv["id"]})
    after = us.ok("get", f"/invoices/{inv['id']}")
    assert after["status"] == "partial" and D(after["amount_due"]) == 600
    assert us.ok("get", f"/invoices/{other['id']}")["status"] == "open"
