"""Email delivery (SMTP). Configure with SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD,
SMTP_FROM and SMTP_TLS (starttls|ssl|none). Without SMTP_HOST, emails are logged instead of
sent, which keeps development and tests self-contained."""
import html
import logging
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from sqlalchemy.orm import Session

from ..models import Document, Organization
from ..money import from_minor
from .ledger import LedgerError, audit

log = logging.getLogger(__name__)
OUTBOX: list[EmailMessage] = []  # last messages, for development / tests when SMTP is not configured


def smtp_configured() -> bool:
    return bool(os.getenv("SMTP_HOST"))


def send(to: str, subject: str, html_body: str, text_body: str, reply_to: str | None = None) -> None:
    msg = EmailMessage()
    msg["From"] = os.getenv("SMTP_FROM", "no-reply@localhost")
    msg["To"] = to
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    if not smtp_configured():
        log.info("SMTP not configured; email to %s not sent: %s", to, subject)
        OUTBOX.append(msg)
        del OUTBOX[:-50]
        return
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587"))
    mode = os.getenv("SMTP_TLS", "starttls")
    cls = smtplib.SMTP_SSL if mode == "ssl" else smtplib.SMTP
    with cls(host, port, timeout=20) as s:
        if mode == "starttls":
            s.starttls()
        if os.getenv("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
        s.send_message(msg)


def _money(minor: int, cur: str) -> str:
    return f"{cur} {from_minor(minor):,.2f}"


def render_document(org: Organization, doc: Document, pay_url: str | None = None) -> tuple[str, str]:
    from .documents import LABEL
    e = html.escape
    label = "Tax Invoice" if doc.doc_type == "invoice" and org.country == "IN" and org.tax_id else LABEL[doc.doc_type]
    rows = "".join(
        f"<tr><td>{e(ln.description)}</td><td align=right>{ln.quantity.normalize():f}</td>"
        f"<td align=right>{_money(ln.amount, doc.currency)}</td><td align=right>{_money(ln.tax_amount, doc.currency)}</td></tr>"
        for ln in doc.lines)
    due = doc.outstanding if doc.status not in ("draft", "void") else doc.due_total
    pay = (f'<p><a href="{e(pay_url)}" style="background:#1f5f8b;color:#fff;padding:10px 16px;'
           f'border-radius:6px;text-decoration:none">Pay {_money(due, doc.currency)} online</a></p>') if pay_url else ""
    tax_id = f"<br>{'GSTIN' if org.country == 'IN' else 'EIN'}: {e(org.tax_id)}" if org.tax_id else ""
    body = f"""<div style="font-family:system-ui,sans-serif;max-width:640px">
<h2>{e(label)} {e(doc.number)}</h2>
<p><b>{e(org.name)}</b>{tax_id}<br>{e(org.address or '')}</p>
<p>To: <b>{e(doc.contact.name)}</b><br>Date: {doc.issue_date}<br>Due: {doc.due_date}</p>
<table width=100% cellpadding=6 style="border-collapse:collapse" border=1>
<tr><th align=left>Item</th><th>Qty</th><th>Amount</th><th>Tax</th></tr>{rows}</table>
<p>Subtotal: {_money(doc.subtotal, doc.currency)}<br>Tax: {_money(doc.tax_total, doc.currency)}<br>
{f'Round off: {_money(doc.round_off, doc.currency)}<br>' if doc.round_off else ''}
<b>Total: {_money(doc.total, doc.currency)}</b><br><b>Amount due: {_money(due, doc.currency)}</b></p>
{pay}<p style="white-space:pre-line">{e(doc.notes or '')}</p></div>"""
    text = (f"{label} {doc.number} from {org.name}\nDate: {doc.issue_date}  Due: {doc.due_date}\n"
            f"Total: {_money(doc.total, doc.currency)}\nAmount due: {_money(due, doc.currency)}\n"
            + (f"Pay online: {pay_url}\n" if pay_url else "") + (doc.notes or ""))
    return body, text


def send_document_email(db: Session, org: Organization, doc: Document, to: str | None, subject: str | None,
                        message: str | None, user_id: int | None) -> str:
    if doc.status == "draft" and doc.doc_type != "quote":
        raise LedgerError("Approve the document before emailing it")
    if doc.status == "void":
        raise LedgerError("A void document cannot be emailed")
    to = to or doc.contact.email
    if not to:
        raise LedgerError(f"'{doc.contact.name}' has no email address")
    from .documents import LABEL
    from .payment_links import active_link_url
    body, text = render_document(org, doc, active_link_url(db, doc))
    if message:
        body = f"<p style='white-space:pre-line'>{html.escape(message)}</p>" + body
        text = message + "\n\n" + text
    send(to, subject or f"{LABEL[doc.doc_type]} {doc.number} from {org.name}", body, text, reply_to=org.email)
    doc.emailed_at = datetime.now(timezone.utc)
    if doc.doc_type == "quote" and doc.status == "draft":
        doc.status = "sent"
    audit(db, org.id, user_id, "email", doc.doc_type, doc.id, {"to": to})
    return to
