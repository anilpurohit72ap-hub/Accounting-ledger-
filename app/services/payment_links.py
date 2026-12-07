"""Online payment links through each business's own Stripe or Razorpay account.

Flow: create a hosted payment page for an invoice's amount due -> the customer pays on the
provider's page -> the provider calls our webhook -> we verify its signature and record the
payment against the invoice into the gateway's deposit account (a bank-type account that tracks
money held by the provider until it is paid out to the real bank).
"""
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Account, Document, Organization, PaymentGateway, PaymentLink
from ..money import from_minor
from . import documents as docs
from .crypto import decrypt, encrypt
from .ledger import LedgerError, audit

STRIPE_API = "https://api.stripe.com/v1"
RAZORPAY_API = "https://api.razorpay.com/v1"
ZERO_DECIMAL = {"JPY", "KRW", "VND"}  # currencies Stripe expects in whole units


def _app_url() -> str:
    return os.getenv("APP_URL", "http://localhost:8000").rstrip("/")


def save_gateway(db: Session, org: Organization, provider: str, secret: str, webhook_secret: str,
                 key_id: str | None, deposit_account_id: int | None, user_id: int) -> PaymentGateway:
    if provider == "razorpay" and not key_id:
        raise LedgerError("Razorpay needs the Key ID as well as the Key Secret")
    if provider == "stripe" and not secret.startswith(("sk_", "rk_")):
        raise LedgerError("Use a Stripe secret key (starts with sk_) or a restricted key (rk_)")
    if deposit_account_id:
        acct = db.get(Account, deposit_account_id)
        if acct is None or acct.org_id != org.id or acct.subtype != "bank":
            raise LedgerError("The deposit account must be a bank-type account")
    else:
        acct = db.execute(select(Account).where(Account.org_id == org.id, Account.subtype == "bank",
                                                Account.name == f"{provider.title()} balance")).scalar_one_or_none()
        if acct is None:
            taken = set(db.execute(select(Account.code).where(Account.org_id == org.id)).scalars())
            code = next(str(c) for c in range(1050, 1100) if str(c) not in taken)
            acct = Account(org_id=org.id, code=code, name=f"{provider.title()} balance", type="asset", subtype="bank",
                           description="Money collected online, held by the provider until paid out")
            db.add(acct)
            db.flush()
    gw = db.execute(select(PaymentGateway).where(PaymentGateway.org_id == org.id,
                                                 PaymentGateway.provider == provider)).scalar_one_or_none()
    if gw is None:
        gw = PaymentGateway(org_id=org.id, provider=provider)
        db.add(gw)
    gw.key_id, gw.secret_enc, gw.webhook_secret_enc = key_id, encrypt(secret), encrypt(webhook_secret)
    gw.deposit_account_id, gw.active = acct.id, True
    db.flush()
    audit(db, org.id, user_id, "configure", "payment_gateway", gw.id, {"provider": provider})
    return gw


def webhook_url(org: Organization, provider: str) -> str:
    return f"{_app_url()}/api/webhooks/{provider}/{org.id}"


def _gateway(db: Session, org: Organization, provider: str | None) -> PaymentGateway:
    stmt = select(PaymentGateway).where(PaymentGateway.org_id == org.id, PaymentGateway.active.is_(True))
    if provider:
        stmt = stmt.where(PaymentGateway.provider == provider)
    gw = db.execute(stmt.order_by(PaymentGateway.id)).scalars().first()
    if gw is None:
        raise LedgerError("Connect Stripe or Razorpay in Settings to accept online payments")
    return gw


def _post(url: str, **kw) -> dict:
    try:
        r = httpx.post(url, timeout=20, **kw)
    except httpx.HTTPError as e:
        raise LedgerError(f"Could not reach the payment provider: {e}")
    if r.status_code >= 400:
        try:
            err = r.json().get("error", {})
            msg = err.get("message") or err.get("description") or r.text
        except ValueError:
            msg = r.text
        raise LedgerError(f"Payment provider refused the request: {msg[:300]}")
    return r.json()


def create_link(db: Session, org: Organization, doc: Document, provider: str | None, user_id: int) -> PaymentLink:
    if doc.doc_type != "invoice" or doc.status not in ("open", "partial"):
        raise LedgerError("Payment links are for approved invoices with an amount due")
    existing = active_link(db, doc)
    if existing is not None:
        return existing
    gw = _gateway(db, org, provider)
    amount, cur = doc.outstanding, doc.currency
    title = f"Invoice {doc.number} from {org.name}"
    if gw.provider == "stripe":
        unit = amount // 100 if cur in ZERO_DECIMAL else amount
        data = _post(f"{STRIPE_API}/checkout/sessions", auth=(decrypt(gw.secret_enc), ""), data={
            "mode": "payment", "client_reference_id": str(doc.id),
            "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": cur.lower(),
            "line_items[0][price_data][unit_amount]": str(unit), "line_items[0][price_data][product_data][name]": title,
            "metadata[org_id]": str(org.id), "metadata[document_id]": str(doc.id),
            "success_url": f"{_app_url()}/static/paid.html", "cancel_url": f"{_app_url()}/static/paid.html?cancelled=1",
            **({"customer_email": doc.contact.email} if doc.contact.email else {}),
        })
        ext_id, url = data["id"], data["url"]
    else:
        data = _post(f"{RAZORPAY_API}/payment_links", auth=(gw.key_id, decrypt(gw.secret_enc)), json={
            "amount": amount, "currency": cur, "accept_partial": False, "description": title[:2048],
            "reference_id": f"{org.id}-{doc.id}-{int(time.time())}",
            "customer": {"name": doc.contact.name, **({"email": doc.contact.email} if doc.contact.email else {})},
            "notify": {"sms": False, "email": False}, "reminder_enable": False,
            "notes": {"org_id": str(org.id), "document_id": str(doc.id)},
            "callback_url": f"{_app_url()}/static/paid.html", "callback_method": "get",
        })
        ext_id, url = data["id"], data["short_url"]
    link = PaymentLink(org_id=org.id, document_id=doc.id, provider=gw.provider, external_id=ext_id, url=url,
                       amount=amount, currency=cur)
    db.add(link)
    db.flush()
    audit(db, org.id, user_id, "create", "payment_link", link.id, {"document": doc.number, "provider": gw.provider})
    return link


def active_link(db: Session, doc: Document) -> PaymentLink | None:
    link = db.execute(select(PaymentLink).where(PaymentLink.document_id == doc.id, PaymentLink.status == "active")
                      .order_by(PaymentLink.id.desc())).scalars().first()
    if link is not None and link.amount != doc.outstanding:  # amount due changed: the old link is stale
        link.status = "cancelled"
        return None
    return link


def active_link_url(db: Session, doc: Document) -> str | None:
    link = active_link(db, doc) if doc.doc_type == "invoice" else None
    return link.url if link else None


# ---------------- webhooks ----------------
def verify_stripe(payload: bytes, header: str, secret: str, tolerance: int = 300) -> None:
    parts = dict(p.split("=", 1) for p in (header or "").split(",") if "=" in p)
    sigs = [v for k, v in (p.split("=", 1) for p in (header or "").split(",") if "=" in p) if k == "v1"]
    ts = parts.get("t")
    if not ts or not sigs:
        raise LedgerError("Missing Stripe signature")
    if abs(time.time() - int(ts)) > tolerance:
        raise LedgerError("Stripe signature timestamp is too old")
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in sigs):
        raise LedgerError("Invalid Stripe signature")


def verify_razorpay(payload: bytes, signature: str, secret: str) -> None:
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    if not signature or not hmac.compare_digest(expected, signature):
        raise LedgerError("Invalid Razorpay signature")


def handle_webhook(db: Session, org: Organization, provider: str, payload: bytes, headers) -> dict:
    gw = _gateway(db, org, provider)
    secret = decrypt(gw.webhook_secret_enc)
    if provider == "stripe":
        verify_stripe(payload, headers.get("stripe-signature", ""), secret)
    else:
        verify_razorpay(payload, headers.get("x-razorpay-signature", ""), secret)
    event = json.loads(payload)
    if provider == "stripe":
        if event.get("type") not in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            return {"ignored": event.get("type")}
        obj = event["data"]["object"]
        if obj.get("payment_status") != "paid":
            return {"ignored": "not paid yet"}
        ext_id, ref = obj["id"], obj.get("payment_intent")
        paid = obj["amount_total"] * (100 if (obj.get("currency") or "").upper() in ZERO_DECIMAL else 1)
    else:
        if event.get("event") != "payment_link.paid":
            return {"ignored": event.get("event")}
        pl = event["payload"]["payment_link"]["entity"]
        ext_id, paid = pl["id"], pl["amount_paid"]
        ref = event["payload"].get("payment", {}).get("entity", {}).get("id")
    link = db.execute(select(PaymentLink).where(PaymentLink.provider == provider, PaymentLink.external_id == ext_id,
                                                PaymentLink.org_id == org.id).with_for_update()).scalar_one_or_none()
    if link is None:
        return {"ignored": "unknown link"}
    if link.status == "paid":
        return {"duplicate": True}  # providers retry webhooks; record each payment once
    doc = db.get(Document, link.document_id)
    amount = min(paid, doc.outstanding)
    payment = None
    if amount > 0 and doc.status in ("open", "partial"):
        payment = docs.record_payment(db, org, doc, {
            "date": datetime.now(timezone.utc).date(), "amount": from_minor(amount),
            "bank_account_id": gw.deposit_account_id, "method": provider.title(), "reference": ref}, None)
    link.status, link.paid_at = "paid", datetime.now(timezone.utc)
    link.payment_id = payment.id if payment else None
    return {"recorded": bool(payment), "document": doc.number}
