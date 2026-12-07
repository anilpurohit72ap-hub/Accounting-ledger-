"""Bank statement import (CSV / OFX), matching and reconciliation."""
import csv
import hashlib
import io
import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    Account, BankRule, BankStatementLine, Contact, Document, JournalEntry, JournalLine, Organization, Payment,
)
from ..money import from_minor, to_minor
from . import documents as docs
from .ledger import Line, LedgerError, audit, post_entry

DATE_KEYS = ("date", "txn date", "transaction date", "value date", "posting date", "tran date", "booking date")
DESC_KEYS = ("description", "narration", "details", "particulars", "transaction details", "memo", "payee", "name",
             "remarks", "transaction remarks")
REF_KEYS = ("reference", "ref", "chq./ref.no.", "cheque no", "chq no", "ref no", "check number", "reference no",
            "utr", "transaction id")
AMOUNT_KEYS = ("amount", "transaction amount", "amt")
OUT_KEYS = ("debit", "withdrawal", "withdrawal amt.", "withdrawal amount", "withdrawals", "debit amount", "dr", "paid out")
IN_KEYS = ("credit", "deposit", "deposit amt.", "deposit amount", "deposits", "credit amount", "cr", "paid in")


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", (h or "").strip().lower().replace("(inr)", "").replace("(usd)", "")).strip()


def _find(headers: list[str], keys) -> int | None:
    normed = [_norm(h) for h in headers]
    for k in keys:
        if k in normed:
            return normed.index(k)
    return None


def parse_amount(raw: str) -> Decimal | None:
    """'1,234.50', '(99.00)', '-5', '250.00 Dr', '1.000 CR' -> signed Decimal. Blank -> None."""
    s = (raw or "").strip().upper()
    if not s or s in ("-", "--"):
        return None
    neg = (s.startswith("(") and s.endswith(")")) or s.startswith("-") or s.endswith("-") or s.endswith("DR")
    digits = re.sub(r"[^\d.]", "", s)
    if not digits or digits == ".":
        return None
    try:
        v = Decimal(digits)
    except InvalidOperation:
        raise LedgerError(f"Cannot read amount '{raw}'")
    return -v if neg else v


def parse_date(raw: str, country: str) -> date:
    """Day-first for India (and most of the world), month-first for the US."""
    s = (raw or "").strip()
    day_first = country != "US"
    formats = ["%Y-%m-%d", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d/%b/%Y", "%b %d, %Y", "%Y%m%d"]
    formats += (["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y"] if day_first
                else ["%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y", "%m-%d-%y"])
    for candidate in (s, s.split(" ")[0], s.split("T")[0]):
        for f in formats:
            try:
                return datetime.strptime(candidate, f).date()
            except ValueError:
                continue
    raise LedgerError(f"Cannot read date '{raw}'")


def parse_csv(text: str, country: str) -> list[dict]:
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    # bank exports often start with account details; the header is the first row naming a date column
    start = next((i for i, r in enumerate(rows[:30]) if _find(r, DATE_KEYS) is not None
                  and (_find(r, AMOUNT_KEYS) is not None or _find(r, OUT_KEYS) is not None)), None)
    if start is None:
        raise LedgerError("Could not find a header row with a date and an amount (or debit/credit) column")
    head = rows[start]
    di, de, rf = _find(head, DATE_KEYS), _find(head, DESC_KEYS), _find(head, REF_KEYS)
    ai, oi, ii = _find(head, AMOUNT_KEYS), _find(head, OUT_KEYS), _find(head, IN_KEYS)
    out = []
    for n, r in enumerate(rows[start + 1:], start=start + 2):
        if not r or all(not c.strip() for c in r) or len(r) <= di or not r[di].strip():
            continue
        try:
            d = parse_date(r[di], country)
        except LedgerError:
            if out:  # trailing summary rows ("Closing balance", totals) end the table
                break
            raise
        if ai is not None:
            amt = parse_amount(r[ai] if ai < len(r) else "")
        else:
            o = parse_amount(r[oi]) if oi is not None and oi < len(r) else None
            i = parse_amount(r[ii]) if ii is not None and ii < len(r) else None
            amt = (abs(i) if i else Decimal(0)) - (abs(o) if o else Decimal(0))
        if not amt:
            continue
        out.append({"date": d, "amount": amt,
                    "description": (r[de].strip() if de is not None and de < len(r) else "") or "(no description)",
                    "reference": r[rf].strip() if rf is not None and rf < len(r) and r[rf].strip() else None})
    if not out:
        raise LedgerError("No transactions found in the file")
    return out


def parse_ofx(text: str) -> list[dict]:
    out = []
    for block in re.findall(r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|(?=</BANKTRANLIST>))", text, re.S | re.I):
        def tag(name):
            m = re.search(rf"<{name}>([^<\r\n]*)", block, re.I)
            return m.group(1).strip() if m else None
        amt, posted = tag("TRNAMT"), tag("DTPOSTED")
        if not amt or not posted:
            continue
        out.append({"date": datetime.strptime(posted[:8], "%Y%m%d").date(), "amount": Decimal(amt.replace(",", ".")),
                    "description": " ".join(x for x in (tag("NAME"), tag("MEMO")) if x) or "(no description)",
                    "reference": tag("FITID") or tag("CHECKNUM")})
    if not out:
        raise LedgerError("No transactions found in the OFX file")
    return out


def _bank_account(db: Session, org: Organization, account_id: int) -> Account:
    a = db.get(Account, account_id)
    if a is None or a.org_id != org.id or a.subtype != "bank":
        raise LedgerError("Bank account not found")
    return a


def import_statement(db: Session, org: Organization, account_id: int, fmt: str, content: str, user_id: int) -> dict:
    bank = _bank_account(db, org, account_id)
    rows = parse_ofx(content) if fmt == "ofx" else parse_csv(content, org.country)
    batch = uuid4().hex[:12]
    seen: Counter = Counter()
    imported = skipped = 0
    for r in rows:
        amount = to_minor(r["amount"])
        key = f"{r['date']}|{amount}|{r['description']}|{r['reference'] or ''}"
        seen[key] += 1  # identical rows in one file are distinct transactions
        fp = hashlib.sha256(f"{bank.id}|{key}|{seen[key]}".encode()).hexdigest()
        exists = db.execute(select(BankStatementLine.id).where(
            BankStatementLine.org_id == org.id, BankStatementLine.bank_account_id == bank.id,
            BankStatementLine.fingerprint == fp)).first()
        if exists:
            skipped += 1
            continue
        db.add(BankStatementLine(org_id=org.id, bank_account_id=bank.id, date=r["date"], description=r["description"][:2000],
                                 reference=(r["reference"] or None) and r["reference"][:100], amount=amount,
                                 fingerprint=fp, import_batch=batch))
        imported += 1
    audit(db, org.id, user_id, "import", "bank_statement", bank.id, {"imported": imported, "skipped": skipped})
    db.flush()
    return {"imported": imported, "duplicates_skipped": skipped, "batch": batch}


def _line(db: Session, org: Organization, line_id: int) -> BankStatementLine:
    ln = db.get(BankStatementLine, line_id)
    if ln is None or ln.org_id != org.id:
        raise LedgerError("Statement line not found")
    db.flush()
    db.refresh(ln, with_for_update=True)
    return ln


def _require_unmatched(ln: BankStatementLine) -> None:
    if ln.status != "unmatched":
        raise LedgerError(f"Statement line is already {ln.status}")


def _matching_rule(db: Session, org: Organization, ln: BankStatementLine) -> BankRule | None:
    rules = db.execute(select(BankRule).where(BankRule.org_id == org.id).order_by(BankRule.priority, BankRule.id)).scalars()
    text = ln.description.lower()
    for r in rules:
        if r.match_text.lower() in text and (r.direction == "any" or (r.direction == "in") == (ln.amount > 0)):
            return r
    return None


def suggestions(db: Session, org: Organization, line_id: int) -> dict:
    ln = _line(db, org, line_id)
    matched_ids = select(BankStatementLine.journal_line_id).where(BankStatementLine.journal_line_id.is_not(None))
    cands = db.execute(
        select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalEntry.org_id == org.id, JournalLine.account_id == ln.bank_account_id,
               (JournalLine.debit - JournalLine.credit) == ln.amount,
               JournalEntry.date.between(ln.date - timedelta(days=10), ln.date + timedelta(days=10)),
               JournalLine.id.not_in(matched_ids))
    ).all()
    entries = sorted(cands, key=lambda c: abs((c[1].date - ln.date).days))
    doc_types = ("invoice", "debit_note") if ln.amount > 0 else ("bill", "credit_note")
    # Every open document that this line could pay (partly or fully): exact amounts first, then
    # documents whose contact is named in the bank description, then the oldest.
    desc = ln.description.lower()
    open_docs = [d for d in db.execute(select(Document).where(
        Document.org_id == org.id, Document.doc_type.in_(doc_types), Document.status.in_(("open", "partial")),
        Document.currency == org.base_currency).order_by(Document.due_date)).scalars() if d.outstanding >= abs(ln.amount)]
    open_docs.sort(key=lambda d: (d.outstanding != abs(ln.amount), d.contact.name.lower() not in desc))
    rule = _matching_rule(db, org, ln)
    return {
        "entries": [{"journal_line_id": jl.id, "entry_id": je.id, "number": je.number, "date": je.date,
                     "memo": je.memo, "amount": from_minor(jl.debit - jl.credit)} for jl, je in entries[:10]],
        "documents": [{"document_id": d.id, "doc_type": d.doc_type, "number": d.number, "contact": d.contact.name,
                       "amount_due": from_minor(d.outstanding), "exact": d.outstanding == abs(ln.amount)}
                      for d in open_docs[:15]],
        "rule": {"id": rule.id, "name": rule.name, "account_id": rule.account_id, "contact_id": rule.contact_id} if rule else None,
    }


def match(db: Session, org: Organization, line_id: int, journal_line_id: int, user_id: int) -> BankStatementLine:
    ln = _line(db, org, line_id)
    _require_unmatched(ln)
    jl = db.get(JournalLine, journal_line_id)
    if jl is None or jl.entry.org_id != org.id or jl.account_id != ln.bank_account_id:
        raise LedgerError("That ledger line is not on this bank account")
    if jl.debit - jl.credit != ln.amount:
        raise LedgerError("Amounts differ; the statement and ledger amounts must be equal")
    if db.execute(select(BankStatementLine.id).where(BankStatementLine.journal_line_id == jl.id)).first():
        raise LedgerError("That ledger line is already matched to another statement line")
    ln.journal_line_id, ln.status = jl.id, "matched"
    audit(db, org.id, user_id, "match", "bank_line", ln.id, {"journal_line": jl.id})
    return ln


def _bank_journal_line(entry: JournalEntry, bank_id: int) -> JournalLine:
    return next(jl for jl in entry.lines if jl.account_id == bank_id)


def create_transaction(db: Session, org: Organization, line_id: int, account_id: int, contact_id: int | None,
                       description: str | None, user_id: int | None) -> BankStatementLine:
    """Book an unmatched statement line (bank fee, interest, card spend...) and match it."""
    ln = _line(db, org, line_id)
    _require_unmatched(ln)
    acct = db.get(Account, account_id)
    if acct is None or acct.org_id != org.id or acct.id == ln.bank_account_id:
        raise LedgerError("Choose the account this money came from / went to")
    if acct.system_key in ("ar", "ap") or acct.subtype == "inventory":
        raise LedgerError("Use 'pay invoice/bill' for customer and vendor payments")
    if contact_id:
        c = db.get(Contact, contact_id)
        if c is None or c.org_id != org.id:
            raise LedgerError("Contact not found")
    amt, memo = abs(ln.amount), description or ln.description
    lines = ([Line(ln.bank_account_id, debit=amt, contact_id=contact_id), Line(acct.id, credit=amt, contact_id=contact_id)]
             if ln.amount > 0 else
             [Line(acct.id, debit=amt, contact_id=contact_id), Line(ln.bank_account_id, credit=amt, contact_id=contact_id)])
    entry = post_entry(db, org, entry_date=ln.date, lines=lines, memo=memo[:500], user_id=user_id, source_type="bank")
    ln.journal_line_id, ln.status = _bank_journal_line(entry, ln.bank_account_id).id, "matched"
    audit(db, org.id, user_id, "create_from_bank", "bank_line", ln.id, {"journal": entry.number})
    return ln


def pay_document(db: Session, org: Organization, line_id: int, document_id: int, user_id: int) -> BankStatementLine:
    """Use a statement line as the payment of an invoice/bill (or note refund) and match it."""
    ln = _line(db, org, line_id)
    _require_unmatched(ln)
    doc = db.get(Document, document_id)
    if doc is None or doc.org_id != org.id:
        raise LedgerError("Document not found")
    money_in = doc.doc_type in ("invoice", "debit_note")
    if money_in != (ln.amount > 0):
        raise LedgerError("Direction differs: money in pays invoices, money out pays bills")
    if doc.currency != org.base_currency:
        raise LedgerError("Record foreign-currency payments from the document, then match the bank line")
    p = docs.record_payment(db, org, doc, {"date": ln.date, "amount": from_minor(abs(ln.amount)),
                                           "bank_account_id": ln.bank_account_id, "method": "Bank",
                                           "reference": ln.reference}, user_id)
    entry = db.get(JournalEntry, p.journal_entry_id)
    ln.journal_line_id, ln.status = _bank_journal_line(entry, ln.bank_account_id).id, "matched"
    return ln


def exclude(db: Session, org: Organization, line_id: int, user_id: int) -> BankStatementLine:
    ln = _line(db, org, line_id)
    _require_unmatched(ln)
    ln.status = "excluded"
    audit(db, org.id, user_id, "exclude", "bank_line", ln.id)
    return ln


def unmatch(db: Session, org: Organization, line_id: int, user_id: int) -> BankStatementLine:
    """Undo a match or exclusion. Transactions created from the line stay; reverse them separately."""
    ln = _line(db, org, line_id)
    ln.journal_line_id, ln.status = None, "unmatched"
    audit(db, org.id, user_id, "unmatch", "bank_line", ln.id)
    return ln


def auto_reconcile(db: Session, org: Organization, account_id: int, user_id: int) -> dict:
    """Match lines with exactly one ledger candidate; book lines that hit a rule."""
    _bank_account(db, org, account_id)
    ids = db.execute(select(BankStatementLine.id).where(
        BankStatementLine.org_id == org.id, BankStatementLine.bank_account_id == account_id,
        BankStatementLine.status == "unmatched").order_by(BankStatementLine.date)).scalars().all()
    matched = ruled = 0
    for lid in ids:
        s = suggestions(db, org, lid)
        if len(s["entries"]) == 1:
            match(db, org, lid, s["entries"][0]["journal_line_id"], user_id)
            matched += 1
        elif not s["entries"] and s["rule"]:
            with db.begin_nested():
                create_transaction(db, org, lid, s["rule"]["account_id"], s["rule"]["contact_id"], None, user_id)
            ruled += 1
    return {"matched": matched, "created_from_rules": ruled, "remaining": len(ids) - matched - ruled}


def reconciliation(db: Session, org: Organization, account_id: int, as_of: date, statement_balance: Decimal | None) -> dict:
    bank = _bank_account(db, org, account_id)
    book = db.execute(select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
                      .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                      .where(JournalEntry.org_id == org.id, JournalLine.account_id == bank.id,
                             JournalEntry.date <= as_of)).scalar_one()
    matched_ids = select(BankStatementLine.journal_line_id).where(BankStatementLine.journal_line_id.is_not(None))
    uncleared = db.execute(select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                           .where(JournalEntry.org_id == org.id, JournalLine.account_id == bank.id,
                                  JournalEntry.date <= as_of, JournalLine.id.not_in(matched_ids))
                           .order_by(JournalEntry.date)).all()
    unc = [{"date": je.date, "number": je.number, "memo": jl.description or je.memo,
            "amount": from_minor(jl.debit - jl.credit), "entry_id": je.id} for jl, je in uncleared]
    unc_total = sum(jl.debit - jl.credit for jl, _ in uncleared)
    unmatched = db.execute(select(func.count(), func.coalesce(func.sum(BankStatementLine.amount), 0)).where(
        BankStatementLine.org_id == org.id, BankStatementLine.bank_account_id == bank.id,
        BankStatementLine.status == "unmatched", BankStatementLine.date <= as_of)).one()
    expected_statement = int(book) - unc_total  # what the bank should show once everything is matched
    out = {"account": {"id": bank.id, "code": bank.code, "name": bank.name}, "as_of": as_of,
           "book_balance": from_minor(int(book)), "uncleared": unc, "uncleared_total": from_minor(unc_total),
           "expected_statement_balance": from_minor(expected_statement),
           "unmatched_statement_lines": unmatched[0], "unmatched_statement_total": from_minor(int(unmatched[1]))}
    if statement_balance is not None:
        diff = to_minor(statement_balance) - expected_statement - int(unmatched[1])
        out["statement_balance"] = statement_balance
        out["difference"] = from_minor(diff)
        out["reconciled"] = diff == 0 and unmatched[0] == 0
    return out
