"""Journal entries, invoices, bills, payments and reports."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..deps import OrgCtx, accountant, viewer
from ..models import Account, Document, JournalEntry, JournalLine, Payment
from ..money import to_minor
from ..schemas import (
    DocIn, DocOut, DocUpdate, JournalIn, JournalOut, PaymentIn, PaymentOut, doc_out, journal_out, payment_out,
)
from ..services import documents as docs
from ..services import reports
from ..services.ledger import Line, LedgerError, audit, post_entry, reverse_entry

router = APIRouter(prefix="/api/orgs/{org_id}")


def today() -> date:
    return date.today()


# ---------------- journals ----------------
@router.get("/journals", response_model=list[JournalOut])
def list_journals(start: date | None = None, end: date | None = None, source_type: str | None = None,
                  limit: int = Query(200, ge=1, le=1000), ctx: OrgCtx = Depends(viewer)):
    stmt = (select(JournalEntry).where(JournalEntry.org_id == ctx.org.id)
            .options(selectinload(JournalEntry.lines).selectinload(JournalLine.account))
            .order_by(JournalEntry.date.desc(), JournalEntry.id.desc()).limit(limit))
    if start:
        stmt = stmt.where(JournalEntry.date >= start)
    if end:
        stmt = stmt.where(JournalEntry.date <= end)
    if source_type:
        stmt = stmt.where(JournalEntry.source_type == source_type)
    return [journal_out(je) for je in ctx.db.execute(stmt).scalars()]


@router.post("/journals", response_model=JournalOut, status_code=201)
def create_journal(body: JournalIn, ctx: OrgCtx = Depends(accountant)):
    lines = [Line(account_id=ln.account_id, debit=to_minor(ln.debit), credit=to_minor(ln.credit),
                  description=ln.description, contact_id=ln.contact_id) for ln in body.lines]
    je = post_entry(ctx.db, ctx.org, entry_date=body.date, lines=lines, memo=body.memo, user_id=ctx.user.id)
    audit(ctx.db, ctx.org.id, ctx.user.id, "create", "journal", je.id, {"number": je.number})
    ctx.db.commit()
    ctx.db.refresh(je)
    return journal_out(je)


def _journal(ctx: OrgCtx, jid: int) -> JournalEntry:
    je = ctx.db.get(JournalEntry, jid)
    if not je or je.org_id != ctx.org.id:
        raise HTTPException(404, "Journal entry not found")
    return je


@router.get("/journals/{jid}", response_model=JournalOut)
def get_journal(jid: int, ctx: OrgCtx = Depends(viewer)):
    return journal_out(_journal(ctx, jid))


@router.post("/journals/{jid}/reverse", response_model=JournalOut)
def reverse_journal(jid: int, on_date: date | None = None, ctx: OrgCtx = Depends(accountant)):
    je = _journal(ctx, jid)
    if je.source_type != "manual":
        raise LedgerError("System-generated entries are reversed by voiding their invoice, bill or payment")
    rev = reverse_entry(ctx.db, ctx.org, je, user_id=ctx.user.id, on_date=on_date)
    audit(ctx.db, ctx.org.id, ctx.user.id, "reverse", "journal", je.id, {"reversal": rev.number})
    ctx.db.commit()
    ctx.db.refresh(rev)
    return journal_out(rev)


# ---------------- invoices & bills ----------------
def _doc_routes(doc_type: str, path: str):
    def _get(ctx: OrgCtx, did: int) -> Document:
        d = ctx.db.get(Document, did)
        if not d or d.org_id != ctx.org.id or d.doc_type != doc_type:
            raise HTTPException(404, f"{doc_type.title()} not found")
        return d

    def _out(ctx: OrgCtx, d: Document) -> DocOut:
        pays = ctx.db.execute(select(Payment).where(Payment.document_id == d.id).order_by(Payment.id)).scalars().all()
        return doc_out(d, today(), pays)

    @router.get(f"/{path}", response_model=list[DocOut], name=f"list_{path}")
    def list_docs(status: str | None = None, contact_id: int | None = None, ctx: OrgCtx = Depends(viewer)):
        stmt = (select(Document).where(Document.org_id == ctx.org.id, Document.doc_type == doc_type)
                .options(selectinload(Document.lines), selectinload(Document.contact))
                .order_by(Document.issue_date.desc(), Document.id.desc()))
        if status == "overdue":
            stmt = stmt.where(Document.status.in_(("open", "partial")), Document.due_date < today())
        elif status:
            stmt = stmt.where(Document.status == status)
        if contact_id:
            stmt = stmt.where(Document.contact_id == contact_id)
        return [doc_out(d, today()) for d in ctx.db.execute(stmt).scalars()]

    @router.post(f"/{path}", response_model=DocOut, status_code=201, name=f"create_{path}")
    def create_doc(body: DocIn, post: bool = False, ctx: OrgCtx = Depends(accountant)):
        d = docs.create_document(ctx.db, ctx.org, doc_type, body.model_dump(), ctx.user.id)
        if post:
            docs.post_document(ctx.db, ctx.org, d, ctx.user.id)
        ctx.db.commit()
        return _out(ctx, d)

    @router.get(f"/{path}/{{did}}", response_model=DocOut, name=f"get_{path}")
    def get_doc(did: int, ctx: OrgCtx = Depends(viewer)):
        return _out(ctx, _get(ctx, did))

    @router.put(f"/{path}/{{did}}", response_model=DocOut, name=f"update_{path}")
    def update_doc(did: int, body: DocUpdate, ctx: OrgCtx = Depends(accountant)):
        d = docs.update_draft(ctx.db, ctx.org, _get(ctx, did), body.model_dump(), ctx.user.id)
        ctx.db.commit()
        return _out(ctx, d)

    @router.delete(f"/{path}/{{did}}", status_code=204, name=f"delete_{path}")
    def delete_doc(did: int, ctx: OrgCtx = Depends(accountant)):
        d = _get(ctx, did)
        if d.status != "draft":
            raise LedgerError("Only drafts can be deleted; void posted documents instead")
        audit(ctx.db, ctx.org.id, ctx.user.id, "delete", doc_type, d.id, {"number": d.number})
        ctx.db.delete(d)
        ctx.db.commit()

    @router.post(f"/{path}/{{did}}/post", response_model=DocOut, name=f"post_{path}")
    def post_doc(did: int, ctx: OrgCtx = Depends(accountant)):
        d = docs.post_document(ctx.db, ctx.org, _get(ctx, did), ctx.user.id)
        ctx.db.commit()
        return _out(ctx, d)

    @router.post(f"/{path}/{{did}}/void", response_model=DocOut, name=f"void_{path}")
    def void_doc(did: int, ctx: OrgCtx = Depends(accountant)):
        d = docs.void_document(ctx.db, ctx.org, _get(ctx, did), ctx.user.id)
        ctx.db.commit()
        return _out(ctx, d)

    @router.post(f"/{path}/{{did}}/payments", response_model=PaymentOut, status_code=201, name=f"pay_{path}")
    def pay_doc(did: int, body: PaymentIn, ctx: OrgCtx = Depends(accountant)):
        p = docs.record_payment(ctx.db, ctx.org, _get(ctx, did), body.model_dump(), ctx.user.id)
        ctx.db.commit()
        return payment_out(p)


_doc_routes("invoice", "invoices")
_doc_routes("bill", "bills")


# ---------------- payments ----------------
@router.get("/payments", response_model=list[PaymentOut])
def list_payments(ctx: OrgCtx = Depends(viewer)):
    rows = ctx.db.execute(select(Payment).where(Payment.org_id == ctx.org.id)
                          .order_by(Payment.date.desc(), Payment.id.desc())).scalars()
    return [payment_out(p) for p in rows]


@router.post("/payments/{pid}/void", response_model=PaymentOut)
def void_payment(pid: int, ctx: OrgCtx = Depends(accountant)):
    p = ctx.db.get(Payment, pid)
    if not p or p.org_id != ctx.org.id:
        raise HTTPException(404, "Payment not found")
    docs.void_payment(ctx.db, ctx.org, p, ctx.user.id)
    ctx.db.commit()
    return payment_out(p)


# ---------------- reports ----------------
@router.get("/reports/dashboard")
def r_dashboard(ctx: OrgCtx = Depends(viewer)):
    return reports.dashboard(ctx.db, ctx.org, today())


@router.get("/reports/trial-balance")
def r_trial_balance(as_of: date | None = None, ctx: OrgCtx = Depends(viewer)):
    return reports.trial_balance(ctx.db, ctx.org, as_of or today())


@router.get("/reports/profit-loss")
def r_profit_loss(start: date | None = None, end: date | None = None, ctx: OrgCtx = Depends(viewer)):
    end = end or today()
    return reports.profit_and_loss(ctx.db, ctx.org, start or reports.fiscal_year_start(ctx.org, end), end)


@router.get("/reports/balance-sheet")
def r_balance_sheet(as_of: date | None = None, ctx: OrgCtx = Depends(viewer)):
    return reports.balance_sheet(ctx.db, ctx.org, as_of or today())


@router.get("/reports/general-ledger/{account_id}")
def r_general_ledger(account_id: int, start: date | None = None, end: date | None = None,
                     ctx: OrgCtx = Depends(viewer)):
    acct = ctx.db.get(Account, account_id)
    if not acct or acct.org_id != ctx.org.id:
        raise HTTPException(404, "Account not found")
    end = end or today()
    return reports.general_ledger(ctx.db, ctx.org, acct, start or reports.fiscal_year_start(ctx.org, end), end)


@router.get("/reports/aging")
def r_aging(type: str = Query("invoice", pattern="^(invoice|bill)$"), as_of: date | None = None,
            ctx: OrgCtx = Depends(viewer)):
    return reports.aging(ctx.db, ctx.org, type, as_of or today())


@router.get("/reports/tax-summary")
def r_tax_summary(start: date | None = None, end: date | None = None, ctx: OrgCtx = Depends(viewer)):
    end = end or today()
    return reports.tax_summary(ctx.db, ctx.org, start or end.replace(day=1), end)
