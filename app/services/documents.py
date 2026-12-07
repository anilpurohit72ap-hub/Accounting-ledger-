"""Invoices (sales) and bills (purchases): build, post, void, pay."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Account, Contact, Document, DocumentLine, Organization, Payment, TaxRate
from ..money import convert, to_minor
from .localization import IN_STATES
from .ledger import Line, LedgerError, audit, next_number, post_entry, reverse_entry, system_account
from .tax import tax_components


def _load_contact(db: Session, org: Organization, contact_id: int, doc_type: str) -> Contact:
    c = db.get(Contact, contact_id)
    if c is None or c.org_id != org.id:
        raise LedgerError("Contact not found")
    wanted = "customer" if doc_type == "invoice" else "vendor"
    if c.kind not in (wanted, "both"):
        raise LedgerError(f"Contact '{c.name}' is not a {wanted}")
    return c


def default_place_of_supply(org: Organization, contact: Contact) -> str | None:
    if org.country != "IN":
        return None
    if contact.country != "IN":
        return "96"  # outside India -> treated as inter-state (IGST / export)
    return contact.state_code or org.state_code


MAX_MINOR = 10**15  # 10 trillion in currency units: far above any real document, well inside BIGINT
CONTROL_SUBTYPES = {"bank", "receivable", "payable", "tax"}


def _validate_place_of_supply(org: Organization, pos: str | None) -> str | None:
    if org.country != "IN":
        return None
    if pos is not None and pos not in IN_STATES:
        raise LedgerError(f"Place of supply '{pos}' is not a valid GST state code")
    return pos


def _resolve_currency(org: Organization, contact: Contact, currency: str | None, rate) -> tuple[str, Decimal]:
    currency = (currency or contact.currency or org.base_currency).upper()
    if currency == org.base_currency:
        return currency, Decimal(1)
    if not rate:
        raise LedgerError(f"exchange_rate is required for {currency} (base currency is {org.base_currency})")
    rate = Decimal(str(rate))
    if rate <= 0:
        raise LedgerError("exchange_rate must be positive")
    return currency, rate


def _build_lines(db: Session, org: Organization, doc: Document, lines_in: list[dict], contact: Contact) -> None:
    if not lines_in:
        raise LedgerError("At least one line is required")
    default_key = "sales" if doc.doc_type == "invoice" else "expenses"
    default_account = system_account(db, org.id, default_key)
    allowed_types = {"income"} if doc.doc_type == "invoice" else {"expense", "asset"}

    new_lines: list[DocumentLine] = []
    subtotal = tax_total = 0
    for pos, li in enumerate(lines_in, start=1):
        qty = Decimal(str(li["quantity"]))
        price = Decimal(str(li["unit_price"]))
        if not qty.is_finite() or not price.is_finite() or qty <= 0 or price < 0:
            raise LedgerError(f"Line {pos}: quantity must be > 0 and price >= 0")
        if qty * price * 100 > MAX_MINOR:
            raise LedgerError(f"Line {pos}: amount is too large")
        account = default_account
        if li.get("account_id"):
            account = db.get(Account, li["account_id"])
            if account is None or account.org_id != org.id:
                raise LedgerError(f"Line {pos}: account not found")
            if account.type not in allowed_types:
                raise LedgerError(f"Line {pos}: account '{account.name}' must be of type {'/'.join(sorted(allowed_types))}")
            if account.subtype in CONTROL_SUBTYPES or account.system_key in ("ar", "ap"):
                raise LedgerError(f"Line {pos}: '{account.name}' is a control account; use a journal entry or payment instead")
        if not account.is_active:
            raise LedgerError(f"Line {pos}: account '{account.name}' is inactive")
        tax_rate = None
        if li.get("tax_rate_id"):
            tax_rate = db.get(TaxRate, li["tax_rate_id"])
            if tax_rate is None or tax_rate.org_id != org.id:
                raise LedgerError(f"Line {pos}: tax rate not found")
            if not tax_rate.is_active:
                raise LedgerError(f"Line {pos}: tax rate '{tax_rate.name}' is inactive")
        net = to_minor(qty * price)
        comps = tax_components(org, tax_rate, net, doc.doc_type, doc.place_of_supply)
        if comps and doc.doc_type == "bill" and tax_rate.kind == "gst" and not contact.tax_id and contact.country == "IN":
            raise LedgerError(f"Line {pos}: '{contact.name}' has no GSTIN. Unregistered vendors cannot charge GST, "
                              "so no input tax credit can be claimed. Add their GSTIN or remove the tax.")
        tax_amt = sum(comps.values())
        new_lines.append(DocumentLine(
            position=pos, description=li["description"], hsn_sac=li.get("hsn_sac"),
            quantity=qty, unit_price=price, account_id=account.id,
            tax_rate_id=tax_rate.id if tax_rate else None,
            amount=net, tax_amount=tax_amt, tax_detail=comps,
        ))
        subtotal += net
        tax_total += tax_amt
    doc.lines[:] = new_lines
    doc.subtotal, doc.tax_total, doc.total = subtotal, tax_total, subtotal + tax_total


def _lines_as_input(doc: Document) -> list[dict]:
    return [{"description": ln.description, "hsn_sac": ln.hsn_sac, "quantity": ln.quantity,
             "unit_price": ln.unit_price, "account_id": ln.account_id, "tax_rate_id": ln.tax_rate_id}
            for ln in doc.lines]


def create_document(db: Session, org: Organization, doc_type: str, data: dict, user_id: int) -> Document:
    """Create a draft. Drafts get a temporary number; the real, gap-free number is assigned on approval."""
    contact = _load_contact(db, org, data["contact_id"], doc_type)
    currency, rate = _resolve_currency(org, contact, data.get("currency"), data.get("exchange_rate"))
    issue = data["issue_date"]
    doc = Document(
        org_id=org.id, doc_type=doc_type, number=f"DRAFT-{uuid4().hex[:12]}",
        reference=data.get("reference"), contact_id=contact.id, issue_date=issue,
        due_date=data.get("due_date") or issue + timedelta(days=30),
        currency=currency, exchange_rate=rate,
        place_of_supply=_validate_place_of_supply(
            org, data.get("place_of_supply") or default_place_of_supply(org, contact)),
        notes=data.get("notes"), status="draft",
    )
    if doc.due_date < doc.issue_date:
        raise LedgerError("Due date cannot be before issue date")
    _build_lines(db, org, doc, data["lines"], contact)
    db.add(doc)
    db.flush()
    doc.number = f"DRAFT-{doc.id}"
    audit(db, org.id, user_id, "create", doc_type, doc.id, {"number": doc.number})
    return doc


def update_draft(db: Session, org: Organization, doc: Document, data: dict, user_id: int) -> Document:
    _lock(db, doc)
    if doc.status != "draft":
        raise LedgerError("Only drafts can be edited; void and re-issue instead")
    contact = doc.contact
    if data.get("contact_id") and data["contact_id"] != doc.contact_id:
        contact = _load_contact(db, org, data["contact_id"], doc.doc_type)
        doc.contact_id, doc.contact = contact.id, contact
        doc.place_of_supply = default_place_of_supply(org, contact)
        doc.currency, doc.exchange_rate = _resolve_currency(org, contact, None, data.get("exchange_rate"))
    elif data.get("exchange_rate") and doc.currency != org.base_currency:
        doc.currency, doc.exchange_rate = _resolve_currency(org, contact, doc.currency, data["exchange_rate"])
    for field in ("reference", "issue_date", "due_date", "notes"):
        if data.get(field) is not None:
            setattr(doc, field, data[field])
    if data.get("place_of_supply") is not None:
        doc.place_of_supply = data["place_of_supply"]
    doc.place_of_supply = _validate_place_of_supply(org, doc.place_of_supply)
    if doc.due_date < doc.issue_date:
        raise LedgerError("Due date cannot be before issue date")
    # Always rebuild: tax depends on the contact and place of supply, not just on the lines.
    _build_lines(db, org, doc, data.get("lines") or _lines_as_input(doc), contact)
    audit(db, org.id, user_id, "update", doc.doc_type, doc.id)
    return doc


def _reversal_date(org: Organization, original: date) -> date:
    """Reverse on the original date if that period is open; otherwise on the first open day (or today)."""
    if org.lock_date and original <= org.lock_date:
        return max(date.today(), org.lock_date + timedelta(days=1))
    return original


def post_document(db: Session, org: Organization, doc: Document, user_id: int) -> Document:
    """Approve a draft: write its journal entry."""
    _lock(db, doc)
    if doc.status != "draft":
        raise LedgerError(f"Document is already {doc.status}")
    if doc.total <= 0:
        raise LedgerError("Cannot post a document with a zero total")
    draft_number = doc.number
    doc.number = next_number(db, org, doc.doc_type)  # assigned on approval => no gaps from deleted drafts
    rate = doc.exchange_rate
    is_invoice = doc.doc_type == "invoice"

    # Aggregate per account: (base, foreign). Positive = the "natural" side for the document.
    per_account: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    sys_cache: dict[str, int] = {}
    for ln in doc.lines:
        per_account[ln.account_id][0] += convert(ln.amount, rate)
        per_account[ln.account_id][1] += ln.amount
        for key, amt in (ln.tax_detail or {}).items():
            if key == "capitalize":
                acct_id = ln.account_id
            else:
                if key not in sys_cache:
                    sys_cache[key] = system_account(db, org.id, key).id
                acct_id = sys_cache[key]
            per_account[acct_id][0] += convert(amt, rate)
            per_account[acct_id][1] += amt

    control = system_account(db, org.id, "ar" if is_invoice else "ap")
    control_base = sum(v[0] for v in per_account.values())
    lines: list[Line] = []
    for acct_id, (base, fc) in per_account.items():
        if is_invoice:
            lines.append(Line(acct_id, credit=base, fc_amount=-fc, contact_id=doc.contact_id))
        else:
            lines.append(Line(acct_id, debit=base, fc_amount=fc, contact_id=doc.contact_id))
    if is_invoice:
        lines.insert(0, Line(control.id, debit=control_base, fc_amount=doc.total, contact_id=doc.contact_id))
    else:
        lines.append(Line(control.id, credit=control_base, fc_amount=-doc.total, contact_id=doc.contact_id))

    label = "Invoice" if is_invoice else "Bill"
    entry = post_entry(
        db, org, entry_date=doc.issue_date, lines=lines, user_id=user_id,
        memo=f"{label} {doc.number} - {doc.contact.name}", source_type=doc.doc_type,
        source_id=doc.id, currency=doc.currency, exchange_rate=rate,
    )
    doc.journal_entry_id = entry.id
    doc.total_base = control_base
    doc.status = "open"
    audit(db, org.id, user_id, "post", doc.doc_type, doc.id,
          {"number": doc.number, "draft": draft_number, "journal": entry.number})
    return doc


def void_document(db: Session, org: Organization, doc: Document, user_id: int, on_date: date | None = None) -> Document:
    _lock(db, doc)
    if doc.status == "draft":
        raise LedgerError("Drafts are deleted, not voided")
    if doc.status == "void":
        raise LedgerError("Document is already void")
    if doc.amount_paid:
        raise LedgerError("Void the payments on this document first")
    from ..models import JournalEntry
    entry = db.get(JournalEntry, doc.journal_entry_id)
    reverse_entry(db, org, entry, user_id=user_id, on_date=on_date or _reversal_date(org, doc.issue_date),
                  memo=f"Void {doc.number}")
    doc.status = "void"
    audit(db, org.id, user_id, "void", doc.doc_type, doc.id)
    return doc


def _lock(db: Session, doc: Document) -> None:
    """Re-read the document under a row lock (SELECT ... FOR UPDATE on PostgreSQL) so that
    concurrent payments/voids on the same document are serialized and see fresh amounts."""
    db.refresh(doc, with_for_update=True)


def _refresh_status(doc: Document) -> None:
    if doc.amount_paid <= 0:
        doc.status = "open"
    elif doc.amount_paid < doc.total:
        doc.status = "partial"
    else:
        doc.status = "paid"


def record_payment(db: Session, org: Organization, doc: Document, data: dict, user_id: int) -> Payment:
    _lock(db, doc)
    if doc.status not in ("open", "partial"):
        raise LedgerError(f"Cannot record a payment on a {doc.status} document")
    amount = to_minor(data["amount"])
    outstanding = doc.total - doc.amount_paid
    if amount <= 0:
        raise LedgerError("Payment amount must be positive")
    if amount > outstanding:
        raise LedgerError(f"Payment exceeds the amount due ({outstanding / 100:.2f} {doc.currency})")
    pay_date: date = data["date"]
    if pay_date < doc.issue_date:
        raise LedgerError("Payment date cannot be before the document date")

    bank = db.get(Account, data.get("bank_account_id")) if data.get("bank_account_id") else system_account(db, org.id, "bank")
    if bank is None or bank.org_id != org.id or bank.subtype != "bank":
        raise LedgerError("Payments must go to/from a bank or cash account")

    if doc.currency == org.base_currency:
        pay_rate = Decimal(1)
    else:
        pay_rate = Decimal(str(data.get("exchange_rate") or doc.exchange_rate))
        if pay_rate <= 0:
            raise LedgerError("exchange_rate must be positive")
    bank_base = convert(amount, pay_rate)
    # Final payment clears the remaining base balance exactly (no rounding residue).
    applied_base = (doc.total_base - doc.amount_paid_base) if amount == outstanding else convert(amount, doc.exchange_rate)

    is_invoice = doc.doc_type == "invoice"
    control = system_account(db, org.id, "ar" if is_invoice else "ap")
    cid = doc.contact_id
    if is_invoice:
        lines = [Line(bank.id, debit=bank_base, fc_amount=amount, contact_id=cid),
                 Line(control.id, credit=applied_base, fc_amount=-amount, contact_id=cid)]
        fx = bank_base - applied_base  # >0 gain
    else:
        lines = [Line(control.id, debit=applied_base, fc_amount=amount, contact_id=cid),
                 Line(bank.id, credit=bank_base, fc_amount=-amount, contact_id=cid)]
        fx = applied_base - bank_base  # >0 gain
    if fx:
        fx_acct = system_account(db, org.id, "fx_gain_loss").id
        lines.append(Line(fx_acct, credit=fx, description="Realized FX gain") if fx > 0
                     else Line(fx_acct, debit=-fx, description="Realized FX loss"))

    payment = Payment(
        org_id=org.id, number=next_number(db, org, "payment"), document_id=doc.id, date=pay_date,
        amount=amount, exchange_rate=pay_rate, applied_base=applied_base, bank_account_id=bank.id,
        method=data.get("method"), reference=data.get("reference"),
    )
    db.add(payment)
    db.flush()
    entry = post_entry(
        db, org, entry_date=pay_date, lines=lines, user_id=user_id,
        memo=f"Payment {payment.number} for {doc.number}", source_type="payment",
        source_id=payment.id, currency=doc.currency, exchange_rate=pay_rate,
    )
    payment.journal_entry_id = entry.id
    doc.amount_paid += amount
    doc.amount_paid_base += applied_base
    _refresh_status(doc)
    audit(db, org.id, user_id, "create", "payment", payment.id,
          {"number": payment.number, "document": doc.number, "amount": amount})
    return payment


def void_payment(db: Session, org: Organization, payment: Payment, user_id: int) -> Payment:
    _lock(db, payment.document)
    db.refresh(payment)
    if payment.status == "void":
        raise LedgerError("Payment is already void")
    from ..models import JournalEntry
    entry = db.get(JournalEntry, payment.journal_entry_id)
    reverse_entry(db, org, entry, user_id=user_id, on_date=_reversal_date(org, payment.date),
                  memo=f"Void {payment.number}")
    doc = payment.document
    doc.amount_paid -= payment.amount
    doc.amount_paid_base -= payment.applied_base
    _refresh_status(doc)
    payment.status = "void"
    audit(db, org.id, user_id, "void", "payment", payment.id)
    return payment


def list_open_documents(db: Session, org_id: int, doc_type: str) -> list[Document]:
    return db.execute(
        select(Document).where(Document.org_id == org_id, Document.doc_type == doc_type,
                               Document.status.in_(("open", "partial")))
    ).scalars().all()
