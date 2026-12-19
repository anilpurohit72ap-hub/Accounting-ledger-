"""Payment, receipt and contra vouchers: money in or out without an invoice or bill.

Each voucher posts one balanced journal entry (source_type "voucher"); voiding posts the reversal.
Amounts are in the business's base currency."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Account, Contact, Organization, Voucher, VoucherLine
from ..money import to_minor
from .documents import _reversal_date
from .ledger import MAX_MINOR, Line, LedgerError, audit, next_number, post_entry, reverse_entry

KINDS = {"payment": "pv", "receipt": "rv", "contra": "cv"}
PARTY_KEYS = {"ar", "ap"}  # customer / supplier balances: a party must be named


def _account(db: Session, org: Organization, account_id: int, what: str) -> Account:
    acct = db.get(Account, account_id)
    if acct is None or acct.org_id != org.id:
        raise LedgerError(f"{what}: account not found")
    if not acct.is_active:
        raise LedgerError(f"{what}: account {acct.name} is inactive")
    return acct


def is_cash(acct: Account) -> bool:
    return acct.type == "asset" and acct.subtype == "bank"


def create_voucher(db: Session, org: Organization, data: dict, user_id: int | None) -> Voucher:
    kind = data["kind"]
    if kind not in KINDS:
        raise LedgerError("Voucher type must be payment, receipt or contra")
    cash = _account(db, org, data["cash_account_id"], "Cash / bank")
    if not is_cash(cash):
        raise LedgerError("Choose a cash or bank account to pay from or receive into")

    contact = None
    if data.get("contact_id"):
        contact = db.get(Contact, data["contact_id"])
        if contact is None or contact.org_id != org.id:
            raise LedgerError("Party not found")

    lines_in = data["lines"]
    if kind == "contra" and len(lines_in) != 1:
        raise LedgerError("A contra voucher moves money to one account")
    lines: list[VoucherLine] = []
    for ln in lines_in:
        acct = _account(db, org, ln["account_id"], "Line")
        amount = to_minor(ln["amount"])
        if amount <= 0:
            raise LedgerError("Amounts must be more than zero")
        if amount > MAX_MINOR:
            raise LedgerError("Amount is too large")
        if kind == "contra":
            if not is_cash(acct):
                raise LedgerError("A contra voucher moves money between cash and bank accounts only")
            if acct.id == cash.id:
                raise LedgerError("Choose two different accounts")
        elif is_cash(acct):
            raise LedgerError(f"{acct.name} is a cash or bank account: use a contra voucher to move money between them")
        if acct.system_key in PARTY_KEYS and contact is None:
            raise LedgerError(f"Choose the party for {acct.name}")
        lines.append(VoucherLine(account_id=acct.id, amount=amount, description=(ln.get("description") or None)))

    total = sum(ln.amount for ln in lines)
    if total > MAX_MINOR:
        raise LedgerError("Amount is too large")
    v = Voucher(org_id=org.id, kind=kind, number=next_number(db, org, KINDS[kind]), date=data["date"],
                contact_id=contact.id if contact else None, cash_account_id=cash.id, amount=total,
                method=data.get("method"), reference=data.get("reference"), narration=data.get("narration"),
                status="posted", created_by=user_id, lines=lines)
    db.add(v)
    db.flush()

    cid = contact.id if contact else None
    narr = data.get("narration")
    if kind == "receipt":  # money in: debit cash/bank, credit each line
        jl = [Line(account_id=cash.id, debit=total, description=narr, contact_id=cid)]
        jl += [Line(account_id=ln.account_id, credit=ln.amount, description=ln.description or narr, contact_id=cid)
               for ln in lines]
    else:  # payment and contra: credit cash/bank, debit each line
        jl = [Line(account_id=cash.id, credit=total, description=narr, contact_id=cid)]
        jl += [Line(account_id=ln.account_id, debit=ln.amount, description=ln.description or narr, contact_id=cid)
               for ln in lines]
    label = {"payment": "Payment voucher", "receipt": "Receipt voucher", "contra": "Contra voucher"}[kind]
    je = post_entry(db, org, entry_date=v.date, lines=jl, memo=f"{label} {v.number}" + (f": {narr}" if narr else ""),
                    user_id=user_id, source_type="voucher", source_id=v.id)
    v.journal_entry_id = je.id
    audit(db, org.id, user_id, "create", "voucher", v.id, {"number": v.number, "amount": total})
    return v


def void_voucher(db: Session, org: Organization, v: Voucher, user_id: int | None, on_date: date | None = None) -> Voucher:
    if v.status == "void":
        raise LedgerError(f"{v.number} is already void")
    if v.journal_entry_id:
        from ..models import JournalEntry
        je = db.get(JournalEntry, v.journal_entry_id)
        reverse_entry(db, org, je, user_id=user_id, on_date=on_date or _reversal_date(org, v.date),
                      memo=f"Void {v.number}")
    v.status = "void"
    audit(db, org.id, user_id, "void", "voucher", v.id, {"number": v.number})
    return v


def list_vouchers(db: Session, org: Organization, kind: str | None = None, limit: int = 500) -> list[Voucher]:
    stmt = select(Voucher).where(Voucher.org_id == org.id).order_by(Voucher.date.desc(), Voucher.id.desc()).limit(limit)
    if kind:
        stmt = stmt.where(Voucher.kind == kind)
    return list(db.execute(stmt).scalars())
