"""Online payment links (Stripe / Razorpay) with signed webhooks. Provider APIs are mocked."""
import hashlib
import hmac
import json
import time
from decimal import Decimal

import httpx
import pytest

from app.services import email
from app.services import payment_links as pl


class FakeResponse:
    def __init__(self, data, status=200):
        self.status_code, self._data, self.text = status, data, json.dumps(data)

    def json(self):
        return self._data


@pytest.fixture()
def provider(monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append((url, kw))
        n = len(calls)
        if "stripe" in url:
            return FakeResponse({"id": f"cs_test_{n}", "url": f"https://checkout.stripe.com/c/cs_test_{n}"})
        return FakeResponse({"id": f"plink_{n}", "short_url": f"https://rzp.io/i/{n}"})

    monkeypatch.setattr(pl.httpx, "post", fake_post)
    return calls


def invoice(api, country, state, amount):
    c = api.ok("post", "/contacts", {"kind": "customer", "name": "Buyer", "country": country, "state_code": state,
                                     "email": "buyer@example.com"})["id"]
    return api.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-11-01",
                                                   "lines": [{"description": "Work", "unit_price": amount}]})


def stripe_event(session_id, amount, secret="whsec_test_secret", ts=None):
    body = json.dumps({"type": "checkout.session.completed", "data": {"object": {
        "id": session_id, "payment_status": "paid", "amount_total": amount, "currency": "usd",
        "payment_intent": "pi_123"}}}).encode()
    ts = ts or int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return body, {"Stripe-Signature": f"t={ts},v1={sig}", "Content-Type": "application/json"}


def test_stripe_link_and_webhook(us, provider):
    inv = invoice(us, "US", "CA", "250")
    r = us.post(f"/invoices/{inv['id']}/payment-link")
    assert r.status_code == 400 and "Connect Stripe" in r.json()["detail"]
    assert us.post("/payment-gateways/stripe", json={}).status_code == 405
    gw = us.ok("put", "/payment-gateways/stripe", {"secret_key": "sk_test_abc12345", "webhook_secret": "whsec_test_secret"})
    assert gw["webhook_url"].endswith(f"/api/webhooks/stripe/{us.org}")
    assert "sk_test" not in json.dumps(us.ok("get", "/payment-gateways"))  # secret never returned

    link = us.ok("post", f"/invoices/{inv['id']}/payment-link")
    assert link["url"] == "https://checkout.stripe.com/c/cs_test_1"
    url, kw = provider[0]
    assert url.endswith("/checkout/sessions") and kw["data"]["line_items[0][price_data][unit_amount]"] == "25000"
    assert kw["auth"][0] == "sk_test_abc12345"
    assert us.ok("post", f"/invoices/{inv['id']}/payment-link")["url"] == link["url"]  # reused, not re-created
    assert len(provider) == 1

    email.OUTBOX.clear()
    us.ok("post", f"/invoices/{inv['id']}/email", {})
    assert "checkout.stripe.com" in email.OUTBOX[-1].get_body(("plain",)).get_content()

    # forged / stale signatures are rejected and record nothing
    body, h = stripe_event("cs_test_1", 25000, secret="wrong")
    assert us.c.post(f"/api/webhooks/stripe/{us.org}", content=body, headers=h).status_code == 400
    body, h = stripe_event("cs_test_1", 25000, ts=int(time.time()) - 3600)
    assert us.c.post(f"/api/webhooks/stripe/{us.org}", content=body, headers=h).status_code == 400
    assert us.ok("get", f"/invoices/{inv['id']}")["status"] == "open"

    body, h = stripe_event("cs_test_1", 25000)
    r = us.c.post(f"/api/webhooks/stripe/{us.org}", content=body, headers=h)
    assert r.status_code == 200 and r.json()["recorded"]
    assert us.c.post(f"/api/webhooks/stripe/{us.org}", content=body, headers=h).json() == {"duplicate": True}
    assert us.ok("get", f"/invoices/{inv['id']}")["status"] == "paid"
    stripe_bal = next(a for a in us.ok("get", "/accounts") if a["name"] == "Stripe balance")
    assert Decimal(stripe_bal["balance"]) == 250
    assert len(us.ok("get", "/payments")) == 1


def test_stale_link_replaced_when_amount_changes(us, provider):
    inv = invoice(us, "US", "CA", "100")
    us.ok("put", "/payment-gateways/stripe", {"secret_key": "sk_test_abc12345", "webhook_secret": "whsec_test_secret"})
    first = us.ok("post", f"/invoices/{inv['id']}/payment-link")["url"]
    us.ok("post", f"/invoices/{inv['id']}/payments", {"date": "2026-11-02", "amount": "40"})
    second = us.ok("post", f"/invoices/{inv['id']}/payment-link")["url"]
    assert first != second and provider[1][1]["data"]["line_items[0][price_data][unit_amount]"] == "6000"
    statuses = [x["status"] for x in us.ok("get", f"/invoices/{inv['id']}/payment-links")]
    assert statuses == ["active", "cancelled"]


def test_razorpay_link_and_webhook(india, provider):
    inv = invoice(india, "IN", "27", "1000")
    india.ok("put", "/payment-gateways/razorpay", {"key_id": "rzp_test_key", "secret_key": "rzp_secret_xyz",
                                                    "webhook_secret": "rzp_webhook_secret"})
    link = india.ok("post", f"/invoices/{inv['id']}/payment-link")
    url, kw = provider[0]
    assert url.endswith("/payment_links") and kw["auth"] == ("rzp_test_key", "rzp_secret_xyz")
    due = int(Decimal(inv["amount_due"]) * 100)
    assert kw["json"]["amount"] == due and kw["json"]["currency"] == "INR"
    body = json.dumps({"event": "payment_link.paid", "payload": {
        "payment_link": {"entity": {"id": "plink_1", "amount_paid": due}},
        "payment": {"entity": {"id": "pay_abc"}}}}).encode()
    bad = india.c.post(f"/api/webhooks/razorpay/{india.org}", content=body, headers={"X-Razorpay-Signature": "00"})
    assert bad.status_code == 400
    sig = hmac.new(b"rzp_webhook_secret", body, hashlib.sha256).hexdigest()
    r = india.c.post(f"/api/webhooks/razorpay/{india.org}", content=body, headers={"X-Razorpay-Signature": sig})
    assert r.status_code == 200 and r.json()["recorded"], r.text
    assert india.ok("get", f"/invoices/{inv['id']}")["status"] == "paid"
    assert link["provider"] == "razorpay"


def test_provider_error_is_reported(us, monkeypatch):
    inv = invoice(us, "US", "CA", "10")
    us.ok("put", "/payment-gateways/stripe", {"secret_key": "sk_test_abc12345", "webhook_secret": "whsec_test_secret"})
    monkeypatch.setattr(pl.httpx, "post", lambda url, **kw: FakeResponse({"error": {"message": "Invalid API Key"}}, 401))
    r = us.post(f"/invoices/{inv['id']}/payment-link")
    assert r.status_code == 400 and "Invalid API Key" in r.json()["detail"]

    def boom(url, **kw):
        raise httpx.ConnectError("no route")
    monkeypatch.setattr(pl.httpx, "post", boom)
    assert us.post(f"/invoices/{inv['id']}/payment-link").status_code == 400


def test_only_admin_configures_gateways(client, us):
    from tests.conftest import signup
    signup(client, "acct@example.com")
    us.ok("post", "/members", {"email": "acct@example.com", "role": "accountant"})
    tok = client.post("/api/auth/login", json={"email": "acct@example.com", "password": "password123"}).json()["access_token"]
    r = client.put(f"/api/orgs/{us.org}/payment-gateways/stripe", headers={"Authorization": f"Bearer {tok}"},
                   json={"secret_key": "sk_test_abc12345", "webhook_secret": "whsec_test_secret"})
    assert r.status_code == 403
