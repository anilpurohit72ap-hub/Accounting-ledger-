"""Financial statements and operational reports (all amounts in base currency)."""
from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Account, Contact, CreditAllocation, Document, JournalEntry, JournalLine, Organization, Payment
from ..money import convert, from_minor
from .localization import IN_STATES

DEBIT_NORMAL = {"asset", "expense"}


def fiscal_year_start(org: Organization, as_of: date) -> date:
    m = org.fiscal_year_start_month
    return date(as_of.year if as_of.month >= m else as_of.year - 1, m, 1)


def _sums(db: Session, org_id: int, start: date | None = None, end: date | None = None,
          exclude_closing: bool = False) -> dict[int, tuple[int, int]]:
    """Debit and credit totals per account. Profit and loss excludes year-end closing entries,
    which would otherwise zero the closed year's income and expenses."""
    stmt = (
        select(JournalLine.account_id, func.coalesce(func.sum(JournalLine.debit), 0),
               func.coalesce(func.sum(JournalLine.credit), 0))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalEntry.org_id == org_id)
        .group_by(JournalLine.account_id)
    )
    if exclude_closing:
        stmt = stmt.where(JournalEntry.source_type != "year_end")
    if start:
        stmt = stmt.where(JournalEntry.date >= start)
    if end:
        stmt = stmt.where(JournalEntry.date <= end)
    return {aid: (int(dr), int(cr)) for aid, dr, cr in db.execute(stmt).all()}


def _accounts(db: Session, org_id: int) -> list[Account]:
    return db.execute(select(Account).where(Account.org_id == org_id).order_by(Account.code)).scalars().all()


def _natural(acct: Account, dr: int, cr: int) -> int:
    return dr - cr if acct.type in DEBIT_NORMAL else cr - dr


def _row(acct: Account, amount: int) -> dict:
    return {"account_id": acct.id, "code": acct.code, "name": acct.name, "amount": from_minor(amount)}


def trial_balance(db: Session, org: Organization, as_of: date) -> dict:
    sums = _sums(db, org.id, end=as_of)
    rows, tdr, tcr = [], 0, 0
    for a in _accounts(db, org.id):
        dr, cr = sums.get(a.id, (0, 0))
        net = dr - cr
        if net == 0:
            continue
        d, c = (net, 0) if net > 0 else (0, -net)
        tdr, tcr = tdr + d, tcr + c
        rows.append({"account_id": a.id, "code": a.code, "name": a.name, "type": a.type,
                     "debit": from_minor(d), "credit": from_minor(c)})
    return {"as_of": as_of, "rows": rows, "total_debit": from_minor(tdr),
            "total_credit": from_minor(tcr), "balanced": tdr == tcr}


def _net_income(db: Session, org: Organization, start: date | None, end: date | None) -> int:
    sums = _sums(db, org.id, start, end)
    total = 0
    for a in _accounts(db, org.id):
        dr, cr = sums.get(a.id, (0, 0))
        if a.type == "income":
            total += cr - dr
        elif a.type == "expense":
            total -= dr - cr
    return total


def profit_and_loss(db: Session, org: Organization, start: date, end: date) -> dict:
    sums = _sums(db, org.id, start, end, exclude_closing=True)
    income, cogs, expenses = [], [], []
    ti = tc = te = 0
    for a in _accounts(db, org.id):
        dr, cr = sums.get(a.id, (0, 0))
        amt = _natural(a, dr, cr)
        if amt == 0:
            continue
        if a.type == "income":
            income.append(_row(a, amt)); ti += amt
        elif a.type == "expense" and a.subtype == "cogs":
            cogs.append(_row(a, amt)); tc += amt
        elif a.type == "expense":
            expenses.append(_row(a, amt)); te += amt
    return {
        "start": start, "end": end,
        "income": income, "total_income": from_minor(ti),
        "cost_of_sales": cogs, "total_cost_of_sales": from_minor(tc),
        "gross_profit": from_minor(ti - tc),
        "expenses": expenses, "total_expenses": from_minor(te),
        "net_profit": from_minor(ti - tc - te),
    }


def balance_sheet(db: Session, org: Organization, as_of: date) -> dict:
    sums = _sums(db, org.id, end=as_of)
    sections = {"asset": [], "liability": [], "equity": []}
    totals = {"asset": 0, "liability": 0, "equity": 0}
    for a in _accounts(db, org.id):
        if a.type not in sections:
            continue
        dr, cr = sums.get(a.id, (0, 0))
        amt = _natural(a, dr, cr)
        if amt == 0:
            continue
        sections[a.type].append(_row(a, amt))
        totals[a.type] += amt
    fy_start = fiscal_year_start(org, as_of)
    from datetime import timedelta
    prior = _net_income(db, org, None, fy_start - timedelta(days=1))
    current = _net_income(db, org, fy_start, as_of)
    if prior:
        sections["equity"].append({"account_id": None, "code": "", "name": "Retained earnings (prior years, unclosed)",
                                   "amount": from_minor(prior)})
    sections["equity"].append({"account_id": None, "code": "", "name": "Current year earnings",
                               "amount": from_minor(current)})
    totals["equity"] += prior + current
    return {
        "as_of": as_of,
        "assets": sections["asset"], "total_assets": from_minor(totals["asset"]),
        "liabilities": sections["liability"], "total_liabilities": from_minor(totals["liability"]),
        "equity": sections["equity"], "total_equity": from_minor(totals["equity"]),
        "total_liabilities_and_equity": from_minor(totals["liability"] + totals["equity"]),
        "balanced": totals["asset"] == totals["liability"] + totals["equity"],
    }


def general_ledger(db: Session, org: Organization, account: Account, start: date, end: date) -> dict:
    from datetime import timedelta
    opening_dr, opening_cr = _sums(db, org.id, end=start - timedelta(days=1)).get(account.id, (0, 0))
    balance = _natural(account, opening_dr, opening_cr)
    opening = balance
    stmt = (
        select(JournalLine, JournalEntry)
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalEntry.org_id == org.id, JournalLine.account_id == account.id,
               JournalEntry.date >= start, JournalEntry.date <= end)
        .order_by(JournalEntry.date, JournalEntry.id, JournalLine.id)
    )
    rows = []
    for ln, je in db.execute(stmt).all():
        balance += _natural(account, ln.debit, ln.credit)
        rows.append({"date": je.date, "entry_id": je.id, "number": je.number,
                     "memo": ln.description or je.memo, "debit": from_minor(ln.debit),
                     "credit": from_minor(ln.credit), "balance": from_minor(balance)})
    return {"account": {"id": account.id, "code": account.code, "name": account.name, "type": account.type},
            "start": start, "end": end, "opening_balance": from_minor(opening),
            "rows": rows, "closing_balance": from_minor(balance)}


BUCKETS = [("current", None, 0), ("1-30", 1, 30), ("31-60", 31, 60), ("61-90", 61, 90), ("90+", 91, None)]


def aging(db: Session, org: Organization, doc_type: str, as_of: date) -> dict:
    """Outstanding receivables/payables by days past due (base currency), as they stood on `as_of`.

    Only payments dated on or before `as_of` count, so a past date shows the historical position.
    Voided payments are ignored entirely (their reversal shares the payment date).
    """
    credit_type = {"invoice": "credit_note", "bill": "debit_note"}[doc_type]
    docs = db.execute(
        select(Document).where(Document.org_id == org.id, Document.doc_type.in_((doc_type, credit_type)),
                               Document.status.in_(("open", "partial", "paid")), Document.issue_date <= as_of)
    ).scalars().all()
    settled: dict[int, int] = defaultdict(int)
    for did, amt in db.execute(
        select(Payment.document_id, func.coalesce(func.sum(Payment.applied_base), 0))
        .where(Payment.org_id == org.id, Payment.status == "posted", Payment.date <= as_of)
        .group_by(Payment.document_id)
    ).all():
        settled[did] += int(amt)
    for a in db.execute(select(CreditAllocation).where(
            CreditAllocation.org_id == org.id, CreditAllocation.status == "posted", CreditAllocation.date <= as_of)).scalars():
        settled[a.credit_id] += a.credit_base
        settled[a.target_id] += a.target_base
    by_contact: dict[int, dict] = {}
    totals = {b[0]: 0 for b in BUCKETS}
    for d in docs:
        outstanding = d.total_base - settled[d.id]
        if outstanding <= 0:
            continue
        if d.doc_type == credit_type:  # unapplied credits reduce what the contact owes / is owed
            outstanding = -outstanding
        days = (as_of - d.due_date).days
        bucket = next(name for name, lo, hi in BUCKETS
                      if (lo is None and days <= 0) or (lo is not None and days >= lo and (hi is None or days <= hi)))
        row = by_contact.setdefault(d.contact_id, {"contact_id": d.contact_id, "name": d.contact.name,
                                                   **{b[0]: 0 for b in BUCKETS}, "total": 0})
        row[bucket] += outstanding
        row["total"] += outstanding
        totals[bucket] += outstanding
    rows = sorted(by_contact.values(), key=lambda r: -r["total"])
    fmt = lambda r: {k: (from_minor(v) if isinstance(v, int) and k not in ("contact_id",) else v) for k, v in r.items()}
    return {"as_of": as_of, "type": doc_type, "buckets": [b[0] for b in BUCKETS],
            "rows": [fmt(r) for r in rows],
            "totals": {k: from_minor(v) for k, v in totals.items()},
            "grand_total": from_minor(sum(totals.values()))}


TAX_KEYS = {
    "US": {"output": ["sales_tax_payable"], "input": []},
    "IN": {"output": ["output_cgst", "output_sgst", "output_igst"],
           "input": ["input_cgst", "input_sgst", "input_igst"]},
}


def tax_summary(db: Session, org: Organization, start: date, end: date) -> dict:
    sums = _sums(db, org.id, start, end)
    accts = {a.system_key: a for a in _accounts(db, org.id) if a.system_key}
    keys = TAX_KEYS[org.country]
    out_rows, in_rows, tout, tin = [], [], 0, 0
    for k in keys["output"]:
        a = accts.get(k)
        if a:
            dr, cr = sums.get(a.id, (0, 0))
            out_rows.append(_row(a, cr - dr)); tout += cr - dr
    for k in keys["input"]:
        a = accts.get(k)
        if a:
            dr, cr = sums.get(a.id, (0, 0))
            in_rows.append(_row(a, dr - cr)); tin += dr - cr
    result = {"start": start, "end": end, "country": org.country,
              "output_tax": out_rows, "total_output_tax": from_minor(tout),
              "input_tax_credit": in_rows, "total_input_tax_credit": from_minor(tin),
              "net_payable": from_minor(tout - tin)}
    if org.country == "IN":
        result["sales_register"] = gst_register(db, org, "invoice", start, end)
        result["purchase_register"] = gst_register(db, org, "bill", start, end)
    return result


def gst_register(db: Session, org: Organization, doc_type: str, start: date, end: date) -> list[dict]:
    """Invoice-wise GST register (basis for GSTR-1 / purchase reconciliation)."""
    docs = db.execute(
        select(Document).where(Document.org_id == org.id, Document.doc_type == doc_type,
                               Document.status.in_(("open", "partial", "paid")),
                               Document.issue_date >= start, Document.issue_date <= end)
        .order_by(Document.issue_date, Document.number)
    ).scalars().all()
    out = []
    for d in docs:
        comp = {"cgst": 0, "sgst": 0, "igst": 0}
        for ln in d.lines:
            for k, v in (ln.tax_detail or {}).items():
                comp[k.split("_")[-1]] = comp.get(k.split("_")[-1], 0) + v
        c: Contact = d.contact
        out.append({
            "document_id": d.id, "number": d.number, "date": d.issue_date, "party": c.name,
            "gstin": c.tax_id, "category": "B2B" if c.tax_id else ("Export" if c.country != "IN" else "B2C"),
            "place_of_supply": f"{d.place_of_supply}-{IN_STATES.get(d.place_of_supply or '', '')}",
            "taxable_value": from_minor(convert(d.subtotal, d.exchange_rate)),
            "cgst": from_minor(convert(comp["cgst"], d.exchange_rate)),
            "sgst": from_minor(convert(comp["sgst"], d.exchange_rate)),
            "igst": from_minor(convert(comp["igst"], d.exchange_rate)),
            "total": from_minor(d.total_base),
        })
    return out


def dashboard(db: Session, org: Organization, today: date) -> dict:
    sums = _sums(db, org.id, end=today)
    accts = _accounts(db, org.id)
    cash = sum(_natural(a, *sums.get(a.id, (0, 0))) for a in accts if a.subtype == "bank")
    ar = sum(_natural(a, *sums.get(a.id, (0, 0))) for a in accts if a.system_key == "ar")
    ap = sum(_natural(a, *sums.get(a.id, (0, 0))) for a in accts if a.system_key == "ap")
    fy = fiscal_year_start(org, today)
    pl = profit_and_loss(db, org, fy, today)
    overdue = db.execute(
        select(func.count()).select_from(Document).where(
            Document.org_id == org.id, Document.doc_type == "invoice",
            Document.status.in_(("open", "partial")), Document.due_date < today)
    ).scalar_one()
    return {"as_of": today, "currency": org.base_currency, "fiscal_year_start": fy,
            "cash": from_minor(cash), "receivables": from_minor(ar), "payables": from_minor(ap),
            "income_ytd": pl["total_income"],
            "expenses_ytd": pl["total_expenses"] + pl["total_cost_of_sales"],
            "net_profit_ytd": pl["net_profit"], "overdue_invoices": overdue}
