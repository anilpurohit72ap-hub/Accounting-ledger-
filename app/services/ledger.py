"""Double-entry ledger core: numbering, posting, reversal, audit."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..models import Account, AuditLog, Contact, JournalEntry, JournalLine, Organization


class LedgerError(ValueError):
    """A business-rule violation; surfaced to the API as HTTP 400."""


@dataclass
class Line:
    account_id: int
    debit: int = 0     # base currency minor units
    credit: int = 0
    description: str | None = None
    contact_id: int | None = None
    fc_amount: int | None = None


MAX_MINOR = 10**15  # per line; keeps every sum far inside a 64-bit BIGINT

PREFIX = {"invoice": "INV", "bill": "BILL", "journal": "JE", "payment": "PAY",
          "credit_note": "CN", "debit_note": "DN", "quote": "QT",
          "pv": "PV", "rv": "RV", "cv": "CV"}


def next_number(db: Session, org: Organization, kind: str) -> str:
    """Allocate the next gap-free number for this org.

    A single atomic UPDATE ... RETURNING increments the counter in the database and holds the
    row lock until the transaction ends, so concurrent requests can never read the same value
    (reading through the ORM would return a stale cached copy). If the transaction rolls back,
    the increment rolls back too, which keeps the sequence gap-free as GST requires.
    """
    col = getattr(Organization, f"seq_{kind}")
    n = db.execute(
        update(Organization).where(Organization.id == org.id)
        .values({col: col + 1}).returning(col)
        .execution_options(synchronize_session=False)
    ).scalar_one() - 1
    return f"{PREFIX[kind]}-{n:05d}"


def check_open_period(org: Organization, d: date) -> None:
    if org.lock_date and d <= org.lock_date:
        raise LedgerError(f"Period is locked up to {org.lock_date.isoformat()}; cannot post on {d.isoformat()}")


def system_account(db: Session, org_id: int, key: str) -> Account:
    acct = db.execute(
        select(Account).where(Account.org_id == org_id, Account.system_key == key)
    ).scalar_one_or_none()
    if acct is None:
        acct = _create_system_account(db, org_id, key)
    return acct


def _create_system_account(db: Session, org_id: int, key: str) -> Account:
    """Businesses created before a system account existed get it on first use: adopt an
    unclaimed account with the template's code and type, or add one at a free code."""
    from .localization import COA
    org = db.get(Organization, org_id)
    tpl = next((t for t in COA.get(org.country, []) if t[4] == key), None)
    if tpl is None:
        raise LedgerError(f"Required system account '{key}' is missing for this organization")
    code, name, typ, sub, _ = tpl
    existing = db.execute(select(Account).where(Account.org_id == org_id, Account.code == code)).scalar_one_or_none()
    if existing is not None and existing.type == typ and existing.system_key is None:
        existing.system_key, existing.subtype = key, sub
        db.flush()
        return existing
    taken = set(db.execute(select(Account.code).where(Account.org_id == org_id)).scalars())
    n = int(code)
    while str(n) in taken:
        n += 1
    acct = Account(org_id=org_id, code=str(n), name=name, type=typ, subtype=sub, system_key=key)
    db.add(acct)
    db.flush()
    return acct


def post_entry(
    db: Session,
    org: Organization,
    *,
    entry_date: date,
    lines: list[Line],
    memo: str | None = None,
    user_id: int | None = None,
    source_type: str = "manual",
    source_id: int | None = None,
    currency: str | None = None,
    exchange_rate: Decimal = Decimal(1),
    reverses_id: int | None = None,
) -> JournalEntry:
    check_open_period(org, entry_date)
    lines = [ln for ln in lines if ln.debit or ln.credit]
    for ln in lines:
        if ln.debit < 0 or ln.credit < 0:
            raise LedgerError("Debit and credit amounts must be positive")
        if ln.debit and ln.credit:
            raise LedgerError("A line cannot have both a debit and a credit")
    if len(lines) < 2:
        raise LedgerError("A journal entry needs at least two non-zero lines")
    total_dr = sum(ln.debit for ln in lines)
    total_cr = sum(ln.credit for ln in lines)
    if total_dr != total_cr:
        raise LedgerError(f"Entry is unbalanced: debits {total_dr / 100:.2f} != credits {total_cr / 100:.2f}")

    if any(ln.debit > MAX_MINOR or ln.credit > MAX_MINOR for ln in lines):
        raise LedgerError("Amount is too large")
    contact_ids = {ln.contact_id for ln in lines if ln.contact_id}
    if contact_ids:
        found = db.execute(select(func.count()).select_from(Contact).where(
            Contact.id.in_(contact_ids), Contact.org_id == org.id)).scalar_one()
        if found != len(contact_ids):
            raise LedgerError("One or more contacts do not exist in this organization")

    account_ids = {ln.account_id for ln in lines}
    accounts = db.execute(
        select(Account).where(Account.id.in_(account_ids), Account.org_id == org.id)
    ).scalars().all()
    if len(accounts) != len(account_ids):
        raise LedgerError("One or more accounts do not exist in this organization")
    inactive = [a.name for a in accounts if not a.is_active]
    if inactive:
        raise LedgerError(f"Inactive account(s): {', '.join(inactive)}")

    entry = JournalEntry(
        org_id=org.id,
        number=next_number(db, org, "journal"),
        date=entry_date,
        memo=memo,
        source_type=source_type,
        source_id=source_id,
        currency=currency or org.base_currency,
        exchange_rate=exchange_rate,
        reverses_id=reverses_id,
        created_by=user_id,
        lines=[
            JournalLine(
                account_id=ln.account_id, debit=ln.debit, credit=ln.credit,
                description=ln.description, contact_id=ln.contact_id, fc_amount=ln.fc_amount,
            )
            for ln in lines
        ],
    )
    db.add(entry)
    db.flush()
    return entry


def reverse_entry(
    db: Session, org: Organization, entry: JournalEntry, *, user_id: int | None,
    on_date: date | None = None, memo: str | None = None,
) -> JournalEntry:
    if entry.reversed_by_id:
        raise LedgerError(f"Entry {entry.number} has already been reversed")
    if entry.reverses_id:
        raise LedgerError("A reversal entry cannot itself be reversed")
    rev = post_entry(
        db, org,
        entry_date=on_date or entry.date,
        memo=memo or f"Reversal of {entry.number}",
        user_id=user_id,
        source_type=entry.source_type,
        source_id=entry.source_id,
        currency=entry.currency,
        exchange_rate=entry.exchange_rate,
        reverses_id=entry.id,
        lines=[
            Line(
                account_id=ln.account_id, debit=ln.credit, credit=ln.debit,
                description=ln.description, contact_id=ln.contact_id,
                fc_amount=-ln.fc_amount if ln.fc_amount is not None else None,
            )
            for ln in entry.lines
        ],
    )
    entry.reversed_by_id = rev.id
    # a reversed entry no longer explains a bank statement line: release any matches
    from ..models import BankStatementLine
    line_ids = [ln.id for ln in entry.lines]
    for bl in db.execute(select(BankStatementLine).where(BankStatementLine.journal_line_id.in_(line_ids))).scalars():
        bl.journal_line_id, bl.status = None, "unmatched"
    return rev


def audit(db: Session, org_id: int, user_id: int | None, action: str, entity: str,
          entity_id: int | None = None, detail: dict | None = None) -> None:
    db.add(AuditLog(org_id=org_id, user_id=user_id, action=action, entity=entity,
                    entity_id=entity_id, detail=detail))
