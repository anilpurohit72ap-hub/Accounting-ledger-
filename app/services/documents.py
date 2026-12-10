"""Sales and purchase documents.

  invoice      sales      increases receivables
  credit_note  sales      decreases receivables (sales return / discount), linked to an invoice
  quote        sales      never posted; can be converted into an invoice
  bill         purchase   increases payables
  debit_note   purchase   decreases payables (purchase return / vendor credit), linked to a bill

Posting builds signed base-currency amounts per account (positive = debit), so one routine
serves all four posted types and every entry balances by construction.
"""
import re
import secrets
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    Account, Contact, CreditAllocation, Document, DocumentLine, Item, JournalEntry, Organization, Payment, TaxRate,
)
from ..money import convert, pct_of, to_minor
from . import inventory
from .ledger import Line, LedgerError, audit, next_number, post_entry, reverse_entry, system_account
from .localization import IN_STATES
from .tax import tax_components

SALES = {"invoice", "credit_note", "quote"}
PURCHASE = {"bill", "debit_note"}
POSTABLE = {"invoice", "credit_note", "bill", "debit_note"}
SIGN = {"invoice": 1, "credit_note": -1, "bill": 1, "debit_note": -1, "quote": 1}
TAX_SIDE = {"invoice": "invoice", "credit_note": "invoice", "quote": "invoice", "bill": "bill", "debit_note": "bill"}
CREDIT_TARGET = {"credit_note": "invoice", "debit_note": "bill"}
LABEL = {"invoice": "Invoice", "credit_note": "Credit note", "quote": "Quote", "bill": "Bill", "debit_note": "Debit note"}
MAX_MINOR = 10**15
CONTROL_SUBTYPES = {"bank", "receivable", "payable", "tax", "inventory"}


def _lock(db: Session, doc: Document) -> None:
    """Re-read under a row lock (SELECT ... FOR UPDATE on PostgreSQL) so concurrent changes serialize.
    Pending changes are flushed first so the re-read cannot discard them."""
    db.flush()
    db.refresh(doc, with_for_update=True)


def _load_contact(db: Session, org: Organization, contact_id: int, doc_type: str) -> Contact:
    c = db.get(Contact, contact_id)
    if c is None or c.org_id != org.id:
        raise LedgerError("Contact not found")
    wanted = "customer" if doc_type in SALES else "vendor"
    if c.kind not in (wanted, "both"):
        raise LedgerError(f"Contact '{c.name}' is not a {wanted}")
    return c


def default_place_of_supply(org: Organization, contact: Contact) -> str | None:
    if org.country != "IN":
        return None
    if contact.country != "IN":
        return "96"  # outside India -> inter-state (IGST / export)
    return contact.state_code or org.state_code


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


# ------------------------------------------------------------------ building lines
def _build_lines(db: Session, org: Organization, doc: Document, lines_in: list[dict], contact: Contact,
                 round_off: bool = False) -> None:
    if not lines_in:
        raise LedgerError("At least one line is required")
    sales = doc.doc_type in SALES
    default_account = system_account(db, org.id, "sales" if sales else "expenses")
    allowed_types = {"income"} if sales else {"expense", "asset"}

    new_lines: list[DocumentLine] = []
    subtotal = tax_total = 0
    for pos, li in enumerate(lines_in, start=1):
        item = None
        if li.get("item_id"):
            item = db.get(Item, li["item_id"])
            if item is None or item.org_id != org.id:
                raise LedgerError(f"Line {pos}: item not found")
            if not item.is_active:
                raise LedgerError(f"Line {pos}: item '{item.name}' is inactive")
        qty = Decimal(str(li.get("quantity") or 1))
        price_in = li.get("unit_price")
        if price_in is None and item is not None:
            price_in = item.sale_price if sales else item.purchase_price
        if price_in is None:
            raise LedgerError(f"Line {pos}: unit price is required")
        price = Decimal(str(price_in))
        if not qty.is_finite() or not price.is_finite() or qty <= 0 or price < 0:
            raise LedgerError(f"Line {pos}: quantity must be > 0 and price >= 0")
        if qty * price * 100 > MAX_MINOR:
            raise LedgerError(f"Line {pos}: amount is too large")

        account_id = li.get("account_id") or (item and (item.income_account_id if sales else item.expense_account_id))
        account = default_account
        if item is not None and item.tracked and not sales:
            account = system_account(db, org.id, "inventory")  # stock purchases are capitalised
        elif account_id:
            account = db.get(Account, account_id)
            if account is None or account.org_id != org.id:
                raise LedgerError(f"Line {pos}: account not found")
            if account.type not in allowed_types:
                raise LedgerError(f"Line {pos}: account '{account.name}' must be of type {'/'.join(sorted(allowed_types))}")
            if account.subtype in CONTROL_SUBTYPES or account.system_key in ("ar", "ap"):
                raise LedgerError(f"Line {pos}: '{account.name}' is a control account; use a journal entry or payment instead")
        if not account.is_active:
            raise LedgerError(f"Line {pos}: account '{account.name}' is inactive")

        tax_rate = None
        tax_id = li.get("tax_rate_id") if "tax_rate_id" in li else (item.tax_rate_id if item else None)
        if tax_id:
            tax_rate = db.get(TaxRate, tax_id)
            if tax_rate is None or tax_rate.org_id != org.id:
                raise LedgerError(f"Line {pos}: tax rate not found")
            if not tax_rate.is_active:
                raise LedgerError(f"Line {pos}: tax rate '{tax_rate.name}' is inactive")
        net = to_minor(qty * price)
        comps = tax_components(org, tax_rate, net, TAX_SIDE[doc.doc_type], doc.place_of_supply)
        if doc.reverse_charge and comps and tax_rate.kind != "gst":
            raise LedgerError("Reverse charge applies to Indian GST only")
        if comps and not sales and tax_rate.kind == "gst" and not contact.tax_id and contact.country == "IN" \
                and not doc.reverse_charge:  # under reverse charge the buyer pays the GST, registered vendor or not
            raise LedgerError(f"Line {pos}: '{contact.name}' has no GSTIN. Unregistered vendors cannot charge GST, "
                              "so no input tax credit can be claimed. Add their GSTIN or remove the tax.")
        tax_amt = sum(comps.values())
        new_lines.append(DocumentLine(
            position=pos, description=li.get("description") or (item.name if item else ""),
            hsn_sac=li.get("hsn_sac") or (item.hsn_sac if item else None),
            unit=li.get("unit") or (item.unit if item else None),
            quantity=qty, unit_price=price, account_id=account.id, item_id=item.id if item else None,
            tax_rate_id=tax_rate.id if tax_rate else None,
            amount=net, tax_amount=tax_amt, tax_detail=comps,
        ))
        if not new_lines[-1].description:
            raise LedgerError(f"Line {pos}: description is required")
        subtotal += net
        tax_total += tax_amt
    doc.lines[:] = new_lines
    doc.subtotal, doc.tax_total = subtotal, tax_total
    if doc.reverse_charge and org.country != "IN":
        raise LedgerError("Reverse charge applies to Indian businesses only")
    # Under reverse charge the supplier does not collect the GST: it stays out of the total.
    total = subtotal + (0 if doc.reverse_charge else tax_total)
    doc.tcs_amount = 0
    if doc.tcs_rate:
        if org.country != "IN":
            raise LedgerError("TCS applies to Indian businesses only")
        if doc.doc_type not in ("invoice", "bill", "quote"):
            raise LedgerError("TCS is charged on invoices and bills; adjust it with a journal entry if needed")
        doc.tcs_amount = pct_of(total, doc.tcs_rate)  # on the sale consideration, including GST
        total += doc.tcs_amount
    doc.round_off = (int((Decimal(total) / 100).quantize(Decimal(1), rounding="ROUND_HALF_UP")) * 100 - total) if round_off else 0
    doc.total = total + doc.round_off
    if doc.doc_type == "bill" and doc.tds_rate:
        if org.country != "IN":
            raise LedgerError("TDS applies to Indian businesses only")
        doc.tds_amount = pct_of(subtotal, doc.tds_rate)
    else:
        doc.tds_amount = 0


def _lines_as_input(doc: Document) -> list[dict]:
    return [{"description": ln.description, "hsn_sac": ln.hsn_sac, "quantity": ln.quantity, "unit": ln.unit,
             "unit_price": ln.unit_price, "account_id": ln.account_id, "tax_rate_id": ln.tax_rate_id,
             "item_id": ln.item_id} for ln in doc.lines]


def _check_original(db: Session, org: Organization, doc: Document, original_id: int | None) -> Document | None:
    if doc.doc_type not in CREDIT_TARGET:
        return None
    if not original_id:
        if org.country == "IN" and doc.doc_type == "credit_note":
            raise LedgerError("Under GST a credit note must reference the original invoice")
        return None
    orig = db.get(Document, original_id)
    if orig is None or orig.org_id != org.id or orig.doc_type != CREDIT_TARGET[doc.doc_type]:
        raise LedgerError(f"Original {CREDIT_TARGET[doc.doc_type]} not found")
    if orig.status in ("draft", "void"):
        raise LedgerError(f"Original {orig.number} is {orig.status}")
    if orig.contact_id != doc.contact_id:
        raise LedgerError(f"{orig.number} belongs to a different contact")
    doc.currency, doc.exchange_rate = orig.currency, orig.exchange_rate
    doc.place_of_supply = orig.place_of_supply
    doc.reverse_charge = orig.reverse_charge  # a note follows the tax treatment of what it adjusts
    return orig


def _check_credit_limit(db: Session, doc: Document, orig: Document | None) -> None:
    if orig is None:
        return
    others = db.execute(select(func.coalesce(func.sum(Document.total), 0)).where(
        Document.original_id == orig.id, Document.status != "void", Document.id != doc.id)).scalar_one()
    if int(others) + doc.total > orig.total:
        avail = (orig.total - int(others)) / 100
        raise LedgerError(f"Credits against {orig.number} cannot exceed its total; {avail:.2f} {orig.currency} remaining")


# ------------------------------------------------------------------ e-way bill transport details
TRANSPORT_MODES = {"road": "1", "rail": "2", "air": "3", "ship": "4"}
TRANSPORT_FIELDS = ("mode", "distance_km", "vehicle_no", "vehicle_type", "transporter_id", "transporter_name",
                    "doc_no", "doc_date", "ewb_no", "ewb_date")


def clean_transport(t: dict | None) -> dict | None:
    """Validate e-way bill transport details (they never affect the ledger)."""
    if not t:
        return None
    out = {k: (str(t[k]).strip() if t.get(k) not in (None, "") else None) for k in TRANSPORT_FIELDS}
    out["mode"] = (out["mode"] or "road").lower()
    if out["mode"] not in TRANSPORT_MODES:
        raise LedgerError("Transport mode must be road, rail, air or ship")
    if out["distance_km"] is not None:
        if not out["distance_km"].isdigit() or not 0 <= int(out["distance_km"]) <= 4000:
            raise LedgerError("Distance must be a whole number of kilometres (0 to 4000)")
        out["distance_km"] = int(out["distance_km"])
    if out["vehicle_no"]:
        out["vehicle_no"] = out["vehicle_no"].upper().replace(" ", "").replace("-", "")
        if not re.fullmatch(r"[A-Z]{2}[0-9A-Z]{4,13}", out["vehicle_no"]):
            raise LedgerError("Vehicle number looks wrong; use the format MH12AB1234")
    if out["transporter_id"]:
        out["transporter_id"] = out["transporter_id"].upper()
        if len(out["transporter_id"]) != 15:
            raise LedgerError("Transporter ID is the transporter's 15-character GSTIN or TRANSIN")
    out["vehicle_type"] = (out["vehicle_type"] or "regular").lower()
    if out["vehicle_type"] not in ("regular", "odc"):
        raise LedgerError("Vehicle type must be regular or odc (over-dimensional cargo)")
    for k in ("doc_date", "ewb_date"):
        if out[k]:
            try:
                out[k] = date.fromisoformat(out[k]).isoformat()
            except ValueError:
                raise LedgerError(f"{k.replace('_', ' ')} must be a date (YYYY-MM-DD)")
    if out["ewb_no"] and not re.fullmatch(r"\d{12}", out["ewb_no"]):
        raise LedgerError("An e-way bill number has 12 digits")
    return out


# ------------------------------------------------------------------ customer view-only link
SHAREABLE = ("invoice", "quote", "credit_note")


def share_document(db: Session, org: Organization, doc: Document, user_id: int | None) -> str:
    """Give the document an unguessable link the customer can open without signing in."""
    if doc.doc_type not in SHAREABLE:
        raise LedgerError("Only invoices, quotes and credit notes can be shared")
    if doc.status == "void":
        raise LedgerError("A void document cannot be shared")
    if doc.status == "draft" and doc.doc_type != "quote":
        raise LedgerError("Approve the document before sharing it")
    if not doc.share_token:
        doc.share_token = secrets.token_urlsafe(24)
        audit(db, org.id, user_id, "share", doc.doc_type, doc.id, {"number": doc.number})
    if doc.doc_type == "quote" and doc.status == "draft":
        doc.status = "sent"
    return doc.share_token


def unshare_document(db: Session, org: Organization, doc: Document, user_id: int | None) -> None:
    if doc.share_token:
        doc.share_token = None
        audit(db, org.id, user_id, "unshare", doc.doc_type, doc.id, {"number": doc.number})


# ------------------------------------------------------------------ create / edit
def create_document(db: Session, org: Organization, doc_type: str, data: dict, user_id: int | None) -> Document:
    """Create a draft. Invoices, bills and notes get their real gap-free number on approval."""
    contact = _load_contact(db, org, data["contact_id"], doc_type)
    is_linked_note = doc_type in CREDIT_TARGET and data.get("original_id")
    currency, rate = (None, Decimal(1)) if is_linked_note else \
        _resolve_currency(org, contact, data.get("currency"), data.get("exchange_rate"))
    issue = data["issue_date"]
    doc = Document(
        org_id=org.id, doc_type=doc_type, number=f"DRAFT-{uuid4().hex[:12]}",
        reference=data.get("reference"), contact_id=contact.id, issue_date=issue,
        due_date=data.get("due_date") or issue + timedelta(days=0 if doc_type in CREDIT_TARGET else 30),
        currency=currency, exchange_rate=rate,
        place_of_supply=_validate_place_of_supply(
            org, data.get("place_of_supply") or default_place_of_supply(org, contact)),
        notes=data.get("notes"), status="draft", recurring_id=data.get("recurring_id"),
        tds_section=data.get("tds_section"),
        tds_rate=Decimal(str(data["tds_rate"])) if data.get("tds_rate") else None,
        reverse_charge=bool(data.get("reverse_charge")),
        tcs_section=data.get("tcs_section"),
        tcs_rate=Decimal(str(data["tcs_rate"])) if data.get("tcs_rate") else None,
        transport=clean_transport(data.get("transport")),
    )
    doc.original_id = data.get("original_id") if doc_type in CREDIT_TARGET else None
    orig = _check_original(db, org, doc, doc.original_id)
    if doc.due_date < doc.issue_date:
        raise LedgerError("Due date cannot be before issue date")
    _build_lines(db, org, doc, data["lines"], contact, bool(data.get("round_off")))
    _check_credit_limit(db, doc, orig)
    db.add(doc)
    db.flush()
    doc.number = next_number(db, org, "quote") if doc_type == "quote" else f"DRAFT-{doc.id}"
    audit(db, org.id, user_id, "create", doc_type, doc.id, {"number": doc.number})
    return doc


def update_draft(db: Session, org: Organization, doc: Document, data: dict, user_id: int) -> Document:
    _lock(db, doc)
    editable = ("draft", "sent") if doc.doc_type == "quote" else ("draft",)
    if doc.status not in editable:
        raise LedgerError("Only drafts can be edited; void and re-issue instead")
    contact = doc.contact
    if data.get("contact_id") and data["contact_id"] != doc.contact_id:
        if doc.original_id:
            raise LedgerError("The contact of a credit/debit note follows its original document")
        contact = _load_contact(db, org, data["contact_id"], doc.doc_type)
        doc.contact_id, doc.contact = contact.id, contact
        doc.place_of_supply = default_place_of_supply(org, contact)
        doc.currency, doc.exchange_rate = _resolve_currency(org, contact, None, data.get("exchange_rate"))
    elif data.get("exchange_rate") and doc.currency != org.base_currency and not doc.original_id:
        doc.currency, doc.exchange_rate = _resolve_currency(org, contact, doc.currency, data["exchange_rate"])
    for field in ("reference", "issue_date", "due_date", "notes", "tds_section"):
        if data.get(field) is not None:
            setattr(doc, field, data[field])
    if "tds_rate" in data and data.get("tds_rate") is not None:
        doc.tds_rate = Decimal(str(data["tds_rate"])) or None
    if data.get("reverse_charge") is not None and not doc.original_id:
        doc.reverse_charge = bool(data["reverse_charge"])
    if "tcs_rate" in data:
        doc.tcs_rate = Decimal(str(data["tcs_rate"])) if data.get("tcs_rate") else None
        doc.tcs_section = data.get("tcs_section") if doc.tcs_rate else None
    if "transport" in data:
        doc.transport = clean_transport(data.get("transport"))
    if data.get("place_of_supply") is not None and not doc.original_id:
        doc.place_of_supply = data["place_of_supply"]
    doc.place_of_supply = _validate_place_of_supply(org, doc.place_of_supply)
    if doc.due_date < doc.issue_date:
        raise LedgerError("Due date cannot be before issue date")
    round_off = data["round_off"] if data.get("round_off") is not None else doc.round_off != 0
    # Always rebuild: tax depends on the contact and place of supply, not just on the lines.
    _build_lines(db, org, doc, data.get("lines") or _lines_as_input(doc), contact, round_off)
    if doc.original_id:
        _check_credit_limit(db, doc, db.get(Document, doc.original_id))
    audit(db, org.id, user_id, "update", doc.doc_type, doc.id)
    return doc


def _reversal_date(org: Organization, original: date) -> date:
    """Reverse on the original date if that period is open; otherwise on the first open day (or today)."""
    if org.lock_date and original <= org.lock_date:
        return max(date.today(), org.lock_date + timedelta(days=1))
    return original


# ------------------------------------------------------------------ posting
def post_document(db: Session, org: Organization, doc: Document, user_id: int | None) -> Document:
    """Approve a draft: assign its number and write its journal entry (and stock movements)."""
    _lock(db, doc)
    t = doc.doc_type
    if t not in POSTABLE:
        raise LedgerError(f"A {LABEL[t].lower()} is not posted to the ledger")
    if doc.status != "draft":
        raise LedgerError(f"Document is already {doc.status}")
    if doc.total <= 0:
        raise LedgerError("Cannot post a document with a zero total")
    orig = db.get(Document, doc.original_id) if doc.original_id else None
    if orig is not None:
        _lock(db, orig)
        if orig.status == "void":
            raise LedgerError(f"Original {orig.number} has been voided")
        _check_credit_limit(db, doc, orig)
    draft_number = doc.number
    doc.number = next_number(db, org, t)

    s, sales, rate = SIGN[t], t in SALES, doc.exchange_rate
    base: dict[int, int] = defaultdict(int)  # signed, + = debit
    fc: dict[int, int] = defaultdict(int)
    sys_ids: dict[str, int] = {}

    def sys(key: str) -> int:
        if key not in sys_ids:
            sys_ids[key] = system_account(db, org.id, key).id
        return sys_ids[key]

    def add(acct: int, amount_fc: int | None = None, amount_base: int | None = None):
        base[acct] += convert(amount_fc, rate) if amount_base is None else amount_base
        if amount_fc is not None:
            fc[acct] += amount_fc

    for ln in doc.lines:
        item = db.get(Item, ln.item_id) if ln.item_id else None
        tracked = item is not None and item.tracked
        if tracked:
            inventory.lock(db, item)
        if sales:
            add(ln.account_id, -s * ln.amount)
            for k, amt in (ln.tax_detail or {}).items():
                if not doc.reverse_charge:  # reverse charge: the customer pays this GST, not us
                    add(sys(k), -s * amt)
            if tracked:
                cost = inventory.cost_of_removal(item, ln.quantity) if s == 1 else inventory.value_of_return(item, ln.quantity)
                add(sys("cogs"), amount_base=s * cost)
                add(sys("inventory"), amount_base=-s * cost)
                inventory.move(db, org, item, doc.issue_date, -s * ln.quantity, -s * cost, t, doc.id)
        else:
            capitalized = (ln.tax_detail or {}).get("capitalize", 0)
            for k, amt in (ln.tax_detail or {}).items():
                if k != "capitalize":
                    add(sys(k), s * amt)  # input tax credit
                    if doc.reverse_charge:  # ...and we owe the same GST to the government, not the vendor
                        add(sys("rcm_payable"), -s * amt)
            line_total = ln.amount + capitalized
            if tracked and s == 1:
                value = convert(line_total, rate)
                add(ln.account_id, line_total, value)
                inventory.move(db, org, item, doc.issue_date, ln.quantity, value, t, doc.id)
            elif tracked:  # purchase return: stock leaves at average cost, price difference to cost of sales
                value, cost = convert(line_total, rate), inventory.cost_of_removal(item, ln.quantity)
                add(ln.account_id, -line_total, -cost)
                add(sys("cogs"), amount_base=-(value - cost))
                inventory.move(db, org, item, doc.issue_date, -ln.quantity, -cost, t, doc.id)
            else:
                add(ln.account_id, s * line_total)
    if doc.tds_amount:
        add(sys("tds_payable"), -s * doc.tds_amount)
    if doc.tcs_amount:  # collected from the customer for the government, or paid to a seller and claimable
        add(sys("tcs_payable") if sales else sys("tcs_receivable"), (-s if sales else s) * doc.tcs_amount)
    if doc.round_off:
        add(sys("round_off"), (-s if sales else s) * doc.round_off)

    control = sys("ar" if sales else "ap")
    control_base = -sum(base.values())
    base[control] += control_base
    fc[control] += (s if sales else -s) * doc.due_total
    lines = [Line(a, debit=v if v > 0 else 0, credit=-v if v < 0 else 0, fc_amount=fc.get(a) or None,
                  contact_id=doc.contact_id) for a, v in base.items() if v]
    entry = post_entry(
        db, org, entry_date=doc.issue_date, lines=lines, user_id=user_id,
        memo=f"{LABEL[t]} {doc.number} - {doc.contact.name}", source_type=t,
        source_id=doc.id, currency=doc.currency, exchange_rate=rate,
    )
    doc.journal_entry_id = entry.id
    doc.total_base = abs(control_base)
    doc.status = "open"
    audit(db, org.id, user_id, "post", t, doc.id, {"number": doc.number, "draft": draft_number, "journal": entry.number})
    if orig is not None and orig.status in ("open", "partial"):
        amount = min(doc.outstanding, orig.outstanding)
        if amount > 0:
            apply_credit(db, org, doc, orig, amount, user_id, on=doc.issue_date)
    return doc


def void_document(db: Session, org: Organization, doc: Document, user_id: int, on_date: date | None = None) -> Document:
    _lock(db, doc)
    if doc.doc_type == "quote":
        raise LedgerError("Quotes are declined or deleted, not voided")
    if doc.status == "draft":
        raise LedgerError("Drafts are deleted, not voided")
    if doc.status == "void":
        raise LedgerError("Document is already void")
    open_credits = db.execute(select(func.count()).select_from(Document).where(
        Document.original_id == doc.id, Document.status != "void")).scalar_one()
    if open_credits:
        raise LedgerError("Void the credit/debit notes issued against this document first")
    on = on_date or _reversal_date(org, doc.issue_date)
    if doc.doc_type in CREDIT_TARGET:  # a voided note releases the invoices/bills it was applied to
        for alloc in db.execute(select(CreditAllocation).where(
                CreditAllocation.credit_id == doc.id, CreditAllocation.status == "posted")).scalars().all():
            _unapply(db, org, alloc, user_id)
    if doc.amount_paid:
        raise LedgerError("Void the payments on this document first")
    entry = db.get(JournalEntry, doc.journal_entry_id)
    reverse_entry(db, org, entry, user_id=user_id, on_date=on, memo=f"Void {doc.number}")
    inventory.reverse_movements(db, org, doc.doc_type, doc.id, on)
    doc.status = "void"
    audit(db, org.id, user_id, "void", doc.doc_type, doc.id)
    return doc


def _refresh_status(doc: Document) -> None:
    if doc.amount_paid <= 0:
        doc.status = "open"
    elif doc.amount_paid < doc.due_total:
        doc.status = "partial"
    else:
        doc.status = "paid"


# ------------------------------------------------------------------ credits
def apply_credit(db: Session, org: Organization, credit: Document, target: Document, amount: int,
                 user_id: int | None, on: date | None = None) -> CreditAllocation:
    """Settle part of an invoice (bill) with a credit note (debit note)."""
    for d in sorted((credit, target), key=lambda d: d.id):  # consistent lock order avoids deadlocks
        _lock(db, d)
    if CREDIT_TARGET.get(credit.doc_type) != target.doc_type:
        raise LedgerError(f"A {LABEL[credit.doc_type].lower()} cannot be applied to a {LABEL[target.doc_type].lower()}")
    if credit.contact_id != target.contact_id or credit.currency != target.currency:
        raise LedgerError("Credit and document must have the same contact and currency")
    for d in (credit, target):
        if d.status not in ("open", "partial"):
            raise LedgerError(f"{d.number} is {d.status}")
    if amount <= 0 or amount > credit.outstanding or amount > target.outstanding:
        raise LedgerError("Amount exceeds what is available on the credit or due on the document")
    on = on or max(credit.issue_date, target.issue_date)
    credit_base = (credit.total_base - credit.amount_paid_base) if amount == credit.outstanding else convert(amount, credit.exchange_rate)
    target_base = (target.total_base - target.amount_paid_base) if amount == target.outstanding else convert(amount, target.exchange_rate)
    diff = target_base - credit_base
    fx_entry = None
    if diff:
        control = system_account(db, org.id, "ar" if target.doc_type == "invoice" else "ap").id
        fx = system_account(db, org.id, "fx_gain_loss").id
        sales = target.doc_type == "invoice"
        # sales: receivables must fall by diff (credit AR); purchases: payables fall by diff (debit AP)
        if (diff > 0) == sales:
            lines = [Line(fx, debit=abs(diff)), Line(control, credit=abs(diff), contact_id=target.contact_id)]
        else:
            lines = [Line(control, debit=abs(diff), contact_id=target.contact_id), Line(fx, credit=abs(diff))]
        fx_entry = post_entry(db, org, entry_date=_reversal_date(org, on), lines=lines, user_id=user_id,
                              source_type="allocation", memo=f"Exchange difference applying {credit.number} to {target.number}")
    alloc = CreditAllocation(org_id=org.id, credit_id=credit.id, target_id=target.id, date=on, amount=amount,
                             credit_base=credit_base, target_base=target_base,
                             fx_journal_id=fx_entry.id if fx_entry else None)
    db.add(alloc)
    for d, b in ((credit, credit_base), (target, target_base)):
        d.amount_paid += amount
        d.amount_paid_base += b
        d.amount_credited += amount
        _refresh_status(d)
    db.flush()
    audit(db, org.id, user_id, "apply_credit", credit.doc_type, credit.id, {"target": target.number, "amount": amount})
    return alloc


def _unapply(db: Session, org: Organization, alloc: CreditAllocation, user_id: int | None) -> None:
    credit, target = db.get(Document, alloc.credit_id), db.get(Document, alloc.target_id)
    for d in sorted((credit, target), key=lambda d: d.id):
        _lock(db, d)
    if alloc.fx_journal_id:
        reverse_entry(db, org, db.get(JournalEntry, alloc.fx_journal_id), user_id=user_id,
                      on_date=_reversal_date(org, alloc.date))
    for d, b in ((credit, alloc.credit_base), (target, alloc.target_base)):
        d.amount_paid -= alloc.amount
        d.amount_paid_base -= b
        d.amount_credited -= alloc.amount
        _refresh_status(d)
    alloc.status = "void"


# ------------------------------------------------------------------ payments
def record_payment(db: Session, org: Organization, doc: Document, data: dict, user_id: int | None) -> Payment:
    """Money in for invoices and vendor debit notes (refunds); money out for bills and credit notes (refunds).
    For invoices of Indian businesses `tds_amount` records TDS the customer deducted."""
    _lock(db, doc)
    if doc.doc_type not in POSTABLE:
        raise LedgerError("Payments are recorded against invoices, bills and notes")
    if doc.status not in ("open", "partial"):
        raise LedgerError(f"Cannot record a payment on a {doc.status} document")
    amount = to_minor(data["amount"])
    tds = to_minor(data.get("tds_amount") or 0)
    tcs = to_minor(data.get("tcs_amount") or 0)
    if (tds or tcs) and (doc.doc_type != "invoice" or org.country != "IN"):
        raise LedgerError("TDS/TCS deducted by the customer applies to invoices of Indian businesses only")
    if amount <= 0 or tds < 0 or tcs < 0:
        raise LedgerError("Payment amount must be positive")
    settle = amount + tds + tcs
    if settle > doc.outstanding:
        raise LedgerError(f"Payment exceeds the amount due ({doc.outstanding / 100:.2f} {doc.currency})")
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
    bank_base, tds_base, tcs_base = convert(amount, pay_rate), convert(tds, pay_rate), convert(tcs, pay_rate)
    # The final settlement clears the remaining base balance exactly (no rounding residue).
    applied_base = (doc.total_base - doc.amount_paid_base) if settle == doc.outstanding else convert(settle, doc.exchange_rate)

    money_in = doc.doc_type in ("invoice", "debit_note")
    control = system_account(db, org.id, "ar" if doc.doc_type in SALES else "ap")
    cid = doc.contact_id
    if money_in:
        lines = [Line(bank.id, debit=bank_base, fc_amount=amount, contact_id=cid),
                 Line(control.id, credit=applied_base, fc_amount=-settle, contact_id=cid)]
        if tds:
            lines.append(Line(system_account(db, org.id, "tds_receivable").id, debit=tds_base,
                              description="TDS deducted by customer", contact_id=cid))
        if tcs:
            lines.append(Line(system_account(db, org.id, "gst_tcs_receivable").id, debit=tcs_base,
                              description="GST TCS deducted by e-commerce operator", contact_id=cid))
        fx = bank_base + tds_base + tcs_base - applied_base  # >0 gain
    else:
        lines = [Line(control.id, debit=applied_base, fc_amount=settle, contact_id=cid),
                 Line(bank.id, credit=bank_base, fc_amount=-amount, contact_id=cid)]
        fx = applied_base - bank_base  # >0 gain
    if fx:
        fx_acct = system_account(db, org.id, "fx_gain_loss").id
        lines.append(Line(fx_acct, credit=fx, description="Realized FX gain") if fx > 0
                     else Line(fx_acct, debit=-fx, description="Realized FX loss"))

    payment = Payment(
        org_id=org.id, number=next_number(db, org, "payment"), document_id=doc.id, date=pay_date,
        amount=amount, tds_amount=tds, tcs_amount=tcs, exchange_rate=pay_rate, applied_base=applied_base, bank_account_id=bank.id,
        method=data.get("method"), reference=data.get("reference"),
    )
    db.add(payment)
    db.flush()
    entry = post_entry(
        db, org, entry_date=pay_date, lines=lines, user_id=user_id,
        memo=f"{'Receipt' if money_in else 'Payment'} {payment.number} for {doc.number}", source_type="payment",
        source_id=payment.id, currency=doc.currency, exchange_rate=pay_rate,
    )
    payment.journal_entry_id = entry.id
    doc.amount_paid += settle
    doc.amount_paid_base += applied_base
    _refresh_status(doc)
    audit(db, org.id, user_id, "create", "payment", payment.id,
          {"number": payment.number, "document": doc.number, "amount": amount, "tds": tds, "tcs": tcs})
    return payment


def void_payment(db: Session, org: Organization, payment: Payment, user_id: int) -> Payment:
    _lock(db, payment.document)
    db.refresh(payment)
    if payment.status == "void":
        raise LedgerError("Payment is already void")
    entry = db.get(JournalEntry, payment.journal_entry_id)
    reverse_entry(db, org, entry, user_id=user_id, on_date=_reversal_date(org, payment.date),
                  memo=f"Void {payment.number}")
    doc = payment.document
    doc.amount_paid -= payment.amount + payment.tds_amount + (payment.tcs_amount or 0)
    doc.amount_paid_base -= payment.applied_base
    _refresh_status(doc)
    payment.status = "void"
    audit(db, org.id, user_id, "void", "payment", payment.id)
    return payment


# ------------------------------------------------------------------ quotes
QUOTE_STATUSES = {"draft", "sent", "accepted", "declined"}


def set_quote_status(db: Session, org: Organization, quote: Document, status: str, user_id: int) -> Document:
    if quote.doc_type != "quote":
        raise LedgerError("Not a quote")
    if quote.status == "converted":
        raise LedgerError("This quote has already been converted to an invoice")
    if status not in QUOTE_STATUSES:
        raise LedgerError(f"Status must be one of {', '.join(sorted(QUOTE_STATUSES))}")
    quote.status = status
    audit(db, org.id, user_id, "status", "quote", quote.id, {"status": status})
    return quote


def convert_quote(db: Session, org: Organization, quote: Document, user_id: int, issue_date: date | None = None) -> Document:
    _lock(db, quote)
    if quote.doc_type != "quote":
        raise LedgerError("Not a quote")
    if quote.status in ("converted", "declined"):
        raise LedgerError(f"Quote is {quote.status}")
    issue = issue_date or date.today()
    inv = create_document(db, org, "invoice", {
        "contact_id": quote.contact_id, "issue_date": issue, "currency": quote.currency,
        "exchange_rate": quote.exchange_rate, "place_of_supply": quote.place_of_supply,
        "reference": quote.number, "notes": quote.notes, "round_off": quote.round_off != 0,
        "reverse_charge": quote.reverse_charge, "tcs_section": quote.tcs_section, "tcs_rate": quote.tcs_rate,
        "lines": _lines_as_input(quote),
    }, user_id)
    quote.status, quote.converted_to_id = "converted", inv.id
    audit(db, org.id, user_id, "convert", "quote", quote.id, {"invoice": inv.id})
    return inv
