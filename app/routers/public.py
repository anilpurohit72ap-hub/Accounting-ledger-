"""Pages a customer can open without an account: the view-only link to an invoice, quote or
credit note that the business shared with them (for example on WhatsApp)."""
import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Document, Organization
from ..schemas import doc_out
from ..services.payment_links import active_link_url

router = APIRouter(prefix="/api/public")

TOKEN = re.compile(r"[A-Za-z0-9_-]{20,48}")
ORG_FIELDS = ("name", "country", "base_currency", "state_code", "tax_id", "address", "city", "postal_code", "email", "phone")
CONTACT_FIELDS = ("name", "country", "state_code", "tax_id", "address", "city", "postal_code")
# Internal bookkeeping details the customer has no need to see
HIDDEN = {"id", "journal_entry_id", "payments", "recurring_id", "converted_to_id", "original_id", "emailed_at",
          "share_token", "total_base", "transport", "contact"}
HIDDEN_LINE = ("account_id", "tax_rate_id", "item_id")


@router.get("/documents/{token}")
def shared_document(token: str, response: Response, db: Session = Depends(get_db)):
    d = db.execute(select(Document).where(Document.share_token == token)).scalar_one_or_none() \
        if TOKEN.fullmatch(token) else None
    if d is None:
        raise HTTPException(404, "This link is not valid or has been turned off")
    org = db.get(Organization, d.org_id)
    out = doc_out(d, date.today()).model_dump(mode="json", exclude=HIDDEN)
    for ln in out["lines"]:
        for k in HIDDEN_LINE:
            ln.pop(k, None)
    pay_url = active_link_url(db, d) if d.status in ("open", "partial") else None
    db.commit()  # active_link_url may retire a stale payment link
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return {
        "document": out,
        "contact": {k: getattr(d.contact, k) for k in CONTACT_FIELDS},
        "org": {k: getattr(org, k) for k in ORG_FIELDS},
        "pay_url": pay_url,
    }
