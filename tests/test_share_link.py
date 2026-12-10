"""View-only links a business sends to its customer (for example on WhatsApp)."""
from tests.test_documents_v2 import customer, gst


def make_invoice(api, post=True):
    c = customer(api, "Ramesh Traders", tax_id="27AABCU9603R1ZM")
    g = gst(api, 5)
    return api.ok("post", f"/invoices?post={str(post).lower()}", {
        "contact_id": c, "issue_date": "2026-12-01",
        "lines": [{"description": "Kapda", "quantity": "2", "unit_price": "500", "tax_rate_id": g}]})


def test_customer_opens_shared_invoice_without_signing_in(india):
    inv = make_invoice(india)
    r = india.ok("post", f"/invoices/{inv['id']}/share")
    token, path = r["token"], r["path"]
    assert path == f"/i/{token}" and len(token) >= 30
    assert india.ok("post", f"/invoices/{inv['id']}/share")["token"] == token  # same link every time

    pub = india.c.get(f"/api/public/documents/{token}")  # no Authorization header
    assert pub.status_code == 200 and pub.headers["x-robots-tag"].startswith("noindex")
    body = pub.json()
    doc = body["document"]
    assert doc["number"] == inv["number"] and doc["total"] == "1050.00" and doc["status"] == "open"
    assert body["contact"]["name"] == "Ramesh Traders" and body["org"]["tax_id"]
    # nothing internal leaks
    for hidden in ("id", "journal_entry_id", "payments", "share_token", "contact"):
        assert hidden not in doc
    assert "account_id" not in doc["lines"][0] and "email" not in body["contact"]

    page = india.c.get(path)
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]

    # the business sees the token on its own copy
    assert india.ok("get", f"/invoices/{inv['id']}")["share_token"] == token


def test_stop_sharing_and_rules(india):
    inv = make_invoice(india)
    token = india.ok("post", f"/invoices/{inv['id']}/share")["token"]
    assert india.c.delete(india.url(f"/invoices/{inv['id']}/share"), headers=india.h).status_code == 204
    assert india.c.get(f"/api/public/documents/{token}").status_code == 404
    assert india.ok("post", f"/invoices/{inv['id']}/share")["token"] != token  # sharing again makes a new link

    draft = make_invoice(india, post=False)
    assert india.post(f"/invoices/{draft['id']}/share").status_code == 400
    assert india.c.get("/api/public/documents/not-a-real-token-xxxxxxxxxxxx").status_code == 404
    assert india.c.get("/api/public/documents/x").status_code == 404
    # bills are never shareable
    assert india.post("/bills/1/share").status_code in (404, 405)


def test_sharing_a_quote_marks_it_sent(india):
    c = customer(india, "Quote Buyer", tax_id="27AABCU9603R1ZM")
    q = india.ok("post", "/quotes", {"contact_id": c, "issue_date": "2026-12-01",
                                     "lines": [{"description": "Work", "unit_price": "1000"}]})
    assert q["status"] == "draft"
    india.ok("post", f"/quotes/{q['id']}/share")
    assert india.ok("get", f"/quotes/{q['id']}")["status"] == "sent"


def test_other_business_cannot_share(india, client):
    from tests.conftest import make_org
    inv = make_invoice(india)
    other = make_org(client, "IN", "27", email="other@example.com")
    assert other.post(f"/invoices/{inv['id']}/share").status_code == 404
