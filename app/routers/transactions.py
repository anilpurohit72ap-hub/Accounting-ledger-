"""Journal entries, invoices, bills, payments and reports."""
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..deps import OrgCtx, accountant, admin, viewer
from ..models import Account, BankRule, BankStatementLine, Contact, Document, InventoryMovement, Item, JournalEntry, JournalLine, Payment, RecurringInvoice, TaxRate, Voucher
from ..money import from_minor, to_minor
from ..schemas import (
    VoucherIn, VoucherOut, voucher_out,
    TransportIn,
    BankCreateIn, BankImportIn, BankLineOut, BankMatchIn, BankPayIn, BankRuleIn, BankRuleOut,
    CreditApplyIn, DocIn, DocOut, DocUpdate, EmailIn, ItemIn, ItemOut, JournalIn, JournalOut, PaymentIn, PaymentOut,
    QuoteStatusIn, RecurringIn, RecurringOut, StockAdjustIn, doc_out, journal_out, payment_out,
)
from ..services import documents as docs
from ..services import banking, compliance, inventory, recurring, reports
from ..services import vouchers as vch
from ..services.email import send_document_email, smtp_configured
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
    if je.source_type not in ("manual", "year_end", "bank"):
        raise LedgerError("System-generated entries are reversed by voiding their invoice, bill or payment")
    rev = reverse_entry(ctx.db, ctx.org, je, user_id=ctx.user.id, on_date=on_date)
    audit(ctx.db, ctx.org.id, ctx.user.id, "reverse", "journal", je.id, {"reversal": rev.number})
    ctx.db.commit()
    ctx.db.refresh(rev)
    return journal_out(rev)


# ---------------- vouchers: payment, receipt, contra ----------------
def _voucher(ctx: OrgCtx, vid: int) -> Voucher:
    v = ctx.db.get(Voucher, vid)
    if not v or v.org_id != ctx.org.id:
        raise HTTPException(404, "Voucher not found")
    return v


@router.get("/vouchers", response_model=list[VoucherOut])
def list_vouchers(kind: Literal["payment", "receipt", "contra"] | None = None, ctx: OrgCtx = Depends(viewer)):
    return [voucher_out(v) for v in vch.list_vouchers(ctx.db, ctx.org, kind)]


@router.post("/vouchers", response_model=VoucherOut, status_code=201)
def create_voucher(body: VoucherIn, ctx: OrgCtx = Depends(accountant)):
    v = vch.create_voucher(ctx.db, ctx.org, body.model_dump(), ctx.user.id)
    ctx.db.commit()
    ctx.db.refresh(v)
    return voucher_out(v)


@router.get("/vouchers/{vid}", response_model=VoucherOut)
def get_voucher(vid: int, ctx: OrgCtx = Depends(viewer)):
    return voucher_out(_voucher(ctx, vid))


@router.post("/vouchers/{vid}/void", response_model=VoucherOut)
def void_voucher(vid: int, ctx: OrgCtx = Depends(accountant)):
    v = vch.void_voucher(ctx.db, ctx.org, _voucher(ctx, vid), ctx.user.id)
    ctx.db.commit()
    ctx.db.refresh(v)
    return voucher_out(v)


# ---------------- invoices, bills, credit/debit notes, quotes ----------------
DOC_PATHS = {"invoice": "invoices", "bill": "bills", "credit_note": "credit-notes",
             "debit_note": "debit-notes", "quote": "quotes"}


def _doc_out(ctx: OrgCtx, d: Document) -> DocOut:
    pays = ctx.db.execute(select(Payment).where(Payment.document_id == d.id).order_by(Payment.id)).scalars().all()
    orig = ctx.db.get(Document, d.original_id).number if d.original_id else None
    return doc_out(d, today(), pays, orig)


def _doc_routes(doc_type: str, path: str):
    def _get(ctx: OrgCtx, did: int) -> Document:
        d = ctx.db.get(Document, did)
        if not d or d.org_id != ctx.org.id or d.doc_type != doc_type:
            raise HTTPException(404, f"{docs.LABEL[doc_type]} not found")
        return d

    _out = _doc_out

    @router.get(f"/{path}", response_model=list[DocOut], name=f"list_{path}")
    def list_docs(status: str | None = None, contact_id: int | None = None, original_id: int | None = None,
                  ctx: OrgCtx = Depends(viewer)):
        stmt = (select(Document).where(Document.org_id == ctx.org.id, Document.doc_type == doc_type)
                .options(selectinload(Document.lines), selectinload(Document.contact))
                .order_by(Document.issue_date.desc(), Document.id.desc()))
        if status == "overdue":
            stmt = stmt.where(Document.status.in_(("open", "partial")), Document.due_date < today())
        elif status:
            stmt = stmt.where(Document.status == status)
        if contact_id:
            stmt = stmt.where(Document.contact_id == contact_id)
        if original_id:
            stmt = stmt.where(Document.original_id == original_id)
        return [doc_out(d, today()) for d in ctx.db.execute(stmt).scalars()]

    @router.post(f"/{path}", response_model=DocOut, status_code=201, name=f"create_{path}")
    def create_doc(body: DocIn, post: bool = False, ctx: OrgCtx = Depends(accountant)):
        data = body.model_dump(exclude_unset=True)
        data["lines"] = [ln.model_dump(exclude_unset=True) for ln in body.lines]
        d = docs.create_document(ctx.db, ctx.org, doc_type, data, ctx.user.id)
        if post and doc_type != "quote":
            docs.post_document(ctx.db, ctx.org, d, ctx.user.id)
        ctx.db.commit()
        return _out(ctx, d)

    @router.get(f"/{path}/{{did}}", response_model=DocOut, name=f"get_{path}")
    def get_doc(did: int, ctx: OrgCtx = Depends(viewer)):
        return _out(ctx, _get(ctx, did))

    @router.put(f"/{path}/{{did}}", response_model=DocOut, name=f"update_{path}")
    def update_doc(did: int, body: DocUpdate, ctx: OrgCtx = Depends(accountant)):
        data = body.model_dump(exclude_unset=True)
        if body.lines is not None:
            data["lines"] = [ln.model_dump(exclude_unset=True) for ln in body.lines]
        d = docs.update_draft(ctx.db, ctx.org, _get(ctx, did), data, ctx.user.id)
        ctx.db.commit()
        return _out(ctx, d)

    @router.delete(f"/{path}/{{did}}", status_code=204, name=f"delete_{path}")
    def delete_doc(did: int, ctx: OrgCtx = Depends(accountant)):
        d = _get(ctx, did)
        deletable = ("draft", "sent", "declined") if doc_type == "quote" else ("draft",)
        if d.status not in deletable:
            raise LedgerError("Only drafts can be deleted; void posted documents instead")
        audit(ctx.db, ctx.org.id, ctx.user.id, "delete", doc_type, d.id, {"number": d.number})
        ctx.db.delete(d)
        ctx.db.commit()

    @router.post(f"/{path}/{{did}}/email", name=f"email_{path}")
    def email_doc(did: int, body: EmailIn, ctx: OrgCtx = Depends(accountant)):
        to = send_document_email(ctx.db, ctx.org, _get(ctx, did), body.to, body.subject, body.message, ctx.user.id)
        ctx.db.commit()
        return {"sent_to": to, "delivered": smtp_configured()}

    if doc_type in docs.SHAREABLE:
        @router.post(f"/{path}/{{did}}/share", name=f"share_{path}")
        def share_doc(did: int, ctx: OrgCtx = Depends(accountant)):
            """Create (or return) the customer's view-only link, e.g. to send on WhatsApp."""
            token = docs.share_document(ctx.db, ctx.org, _get(ctx, did), ctx.user.id)
            ctx.db.commit()
            return {"token": token, "path": f"/i/{token}"}

        @router.delete(f"/{path}/{{did}}/share", status_code=204, name=f"unshare_{path}")
        def unshare_doc(did: int, ctx: OrgCtx = Depends(accountant)):
            """Stop sharing: the old link stops working at once."""
            docs.unshare_document(ctx.db, ctx.org, _get(ctx, did), ctx.user.id)
            ctx.db.commit()

    if doc_type == "quote":
        @router.post(f"/{path}/{{did}}/status", response_model=DocOut, name="quote_status")
        def quote_status(did: int, body: QuoteStatusIn, ctx: OrgCtx = Depends(accountant)):
            d = docs.set_quote_status(ctx.db, ctx.org, _get(ctx, did), body.status, ctx.user.id)
            ctx.db.commit()
            return _out(ctx, d)

        @router.post(f"/{path}/{{did}}/convert", response_model=DocOut, status_code=201, name="quote_convert")
        def quote_convert(did: int, issue_date: date | None = None, ctx: OrgCtx = Depends(accountant)):
            inv = docs.convert_quote(ctx.db, ctx.org, _get(ctx, did), ctx.user.id, issue_date)
            ctx.db.commit()
            return doc_out(inv, today())
        return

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

    if doc_type in docs.CREDIT_TARGET:
        @router.post(f"/{path}/{{did}}/apply", response_model=DocOut, name=f"apply_{path}")
        def apply_doc(did: int, body: CreditApplyIn, ctx: OrgCtx = Depends(accountant)):
            credit = _get(ctx, did)
            target = ctx.db.get(Document, body.target_id)
            if not target or target.org_id != ctx.org.id:
                raise HTTPException(404, "Document not found")
            docs.apply_credit(ctx.db, ctx.org, credit, target, to_minor(body.amount), ctx.user.id)
            ctx.db.commit()
            return _out(ctx, credit)


for _t, _p in DOC_PATHS.items():
    _doc_routes(_t, _p)


# ---------------- items & inventory ----------------
def _item(ctx: OrgCtx, item_id: int) -> Item:
    it = ctx.db.get(Item, item_id)
    if not it or it.org_id != ctx.org.id:
        raise HTTPException(404, "Item not found")
    return it


def _check_item_refs(ctx: OrgCtx, data: dict) -> None:
    for key, types in (("income_account_id", {"income"}), ("expense_account_id", {"expense", "asset"})):
        if data.get(key):
            a = ctx.db.get(Account, data[key])
            if not a or a.org_id != ctx.org.id or a.type not in types:
                raise LedgerError(f"{key}: account not found or of the wrong type")
    if data.get("tax_rate_id"):
        t = ctx.db.get(TaxRate, data["tax_rate_id"])
        if not t or t.org_id != ctx.org.id:
            raise LedgerError("Tax rate not found")


@router.get("/items", response_model=list[ItemOut])
def list_items(ctx: OrgCtx = Depends(viewer)):
    return ctx.db.execute(select(Item).where(Item.org_id == ctx.org.id).order_by(Item.name)).scalars().all()


@router.post("/items", response_model=ItemOut, status_code=201)
def create_item(body: ItemIn, ctx: OrgCtx = Depends(accountant)):
    data = body.model_dump()
    _check_item_refs(ctx, data)
    it = Item(org_id=ctx.org.id, qty_on_hand=Decimal(0), stock_value=0, **data)
    ctx.db.add(it)
    ctx.db.flush()
    audit(ctx.db, ctx.org.id, ctx.user.id, "create", "item", it.id, {"name": it.name})
    ctx.db.commit()
    return it


@router.get("/items/{item_id}", response_model=ItemOut)
def get_item(item_id: int, ctx: OrgCtx = Depends(viewer)):
    return _item(ctx, item_id)


@router.put("/items/{item_id}", response_model=ItemOut)
def update_item(item_id: int, body: ItemIn, ctx: OrgCtx = Depends(accountant)):
    it = _item(ctx, item_id)
    data = body.model_dump()
    if data["kind"] != it.kind and (it.qty_on_hand != 0 or it.stock_value != 0):
        raise LedgerError("Cannot change the type of an item that has stock")
    _check_item_refs(ctx, data)
    for k, v in data.items():
        setattr(it, k, v)
    audit(ctx.db, ctx.org.id, ctx.user.id, "update", "item", it.id)
    ctx.db.commit()
    return it


@router.post("/items/{item_id}/adjust", response_model=ItemOut)
def adjust_item(item_id: int, body: StockAdjustIn, ctx: OrgCtx = Depends(accountant)):
    it = _item(ctx, item_id)
    if body.account_id:
        a = ctx.db.get(Account, body.account_id)
        if not a or a.org_id != ctx.org.id or a.subtype in ("bank", "receivable", "payable", "inventory"):
            raise LedgerError("Choose an expense or equity account for the adjustment")
    inventory.adjust(ctx.db, ctx.org, it, on=body.date, qty_change=body.qty_change, unit_cost=body.unit_cost,
                     account_id=body.account_id, reason=body.reason, user_id=ctx.user.id)
    ctx.db.commit()
    return it


@router.get("/items/{item_id}/movements")
def item_movements(item_id: int, ctx: OrgCtx = Depends(viewer)):
    _item(ctx, item_id)
    rows = ctx.db.execute(select(InventoryMovement).where(InventoryMovement.item_id == item_id)
                          .order_by(InventoryMovement.date, InventoryMovement.id)).scalars()
    qty, out = Decimal(0), []
    for m in rows:
        qty += m.qty
        out.append({"date": m.date, "qty": m.qty, "value": from_minor(m.value), "balance_qty": qty,
                    "source_type": m.source_type, "source_id": m.source_id, "note": m.note})
    return out


@router.get("/reports/stock")
def r_stock(as_of: date | None = None, ctx: OrgCtx = Depends(viewer)):
    return inventory.stock_report(ctx.db, ctx.org, as_of or today())


# ---------------- recurring invoices ----------------
def _recurring(ctx: OrgCtx, rid: int) -> RecurringInvoice:
    r = ctx.db.get(RecurringInvoice, rid)
    if not r or r.org_id != ctx.org.id:
        raise HTTPException(404, "Recurring invoice not found")
    return r


def _recurring_data(ctx: OrgCtx, body: RecurringIn) -> dict:
    data = body.model_dump(mode="json")
    tpl_keys = ("currency", "exchange_rate", "place_of_supply", "notes", "round_off")
    template = {k: data.pop(k) for k in tpl_keys}
    template["lines"] = [ln.model_dump(mode="json", exclude_unset=True) for ln in body.lines]
    data.pop("lines")
    data["template"] = template
    data["start_date"], data["end_date"] = body.start_date, body.end_date
    recurring.validate(data)
    # dry run: the template must produce a valid invoice
    with ctx.db.begin_nested() as sp:
        docs.create_document(ctx.db, ctx.org, "invoice", {
            "contact_id": body.contact_id, "issue_date": body.start_date, **{k: template[k] for k in tpl_keys},
            "lines": template["lines"]}, None)
        sp.rollback()
    return data


@router.get("/recurring", response_model=list[RecurringOut])
def list_recurring(ctx: OrgCtx = Depends(viewer)):
    return ctx.db.execute(select(RecurringInvoice).where(RecurringInvoice.org_id == ctx.org.id)
                          .order_by(RecurringInvoice.next_date)).scalars().all()


@router.post("/recurring", response_model=RecurringOut, status_code=201)
def create_recurring(body: RecurringIn, ctx: OrgCtx = Depends(accountant)):
    data = _recurring_data(ctx, body)
    r = RecurringInvoice(org_id=ctx.org.id, next_date=body.start_date, **data)
    ctx.db.add(r)
    ctx.db.flush()
    audit(ctx.db, ctx.org.id, ctx.user.id, "create", "recurring", r.id, {"name": r.name})
    ctx.db.commit()
    return r


@router.put("/recurring/{rid}", response_model=RecurringOut)
def update_recurring(rid: int, body: RecurringIn, ctx: OrgCtx = Depends(accountant)):
    r = _recurring(ctx, rid)
    data = _recurring_data(ctx, body)
    for k, v in data.items():
        setattr(r, k, v)
    if r.occurrences == 0:
        r.next_date = r.start_date
    audit(ctx.db, ctx.org.id, ctx.user.id, "update", "recurring", r.id)
    ctx.db.commit()
    return r


@router.delete("/recurring/{rid}", status_code=204)
def delete_recurring(rid: int, ctx: OrgCtx = Depends(accountant)):
    r = _recurring(ctx, rid)
    audit(ctx.db, ctx.org.id, ctx.user.id, "delete", "recurring", r.id, {"name": r.name})
    ctx.db.delete(r)
    ctx.db.commit()


@router.post("/recurring/run")
def run_recurring(ctx: OrgCtx = Depends(accountant)):
    """Generate any invoices that are due now (the server also does this automatically)."""
    ctx.db.commit()
    ids = recurring.run_due(ctx.db, today(), org_id=ctx.org.id)
    return {"created": ids}


# ---------------- banking ----------------
@router.post("/bank/import")
def bank_import(body: BankImportIn, ctx: OrgCtx = Depends(accountant)):
    r = banking.import_statement(ctx.db, ctx.org, body.account_id, body.format, body.content, ctx.user.id)
    ctx.db.commit()
    return r


@router.get("/bank/lines", response_model=list[BankLineOut])
def bank_lines(account_id: int, status: str | None = None, ctx: OrgCtx = Depends(viewer)):
    stmt = (select(BankStatementLine).where(BankStatementLine.org_id == ctx.org.id,
                                            BankStatementLine.bank_account_id == account_id)
            .order_by(BankStatementLine.date.desc(), BankStatementLine.id.desc()))
    if status:
        stmt = stmt.where(BankStatementLine.status == status)
    return ctx.db.execute(stmt).scalars().all()


@router.get("/bank/lines/{lid}/suggestions")
def bank_suggestions(lid: int, ctx: OrgCtx = Depends(viewer)):
    return banking.suggestions(ctx.db, ctx.org, lid)


@router.post("/bank/lines/{lid}/match", response_model=BankLineOut)
def bank_match(lid: int, body: BankMatchIn, ctx: OrgCtx = Depends(accountant)):
    ln = banking.match(ctx.db, ctx.org, lid, body.journal_line_id, ctx.user.id)
    ctx.db.commit()
    return ln


@router.post("/bank/lines/{lid}/create", response_model=BankLineOut)
def bank_create(lid: int, body: BankCreateIn, ctx: OrgCtx = Depends(accountant)):
    ln = banking.create_transaction(ctx.db, ctx.org, lid, body.account_id, body.contact_id, body.description, ctx.user.id)
    ctx.db.commit()
    return ln


@router.post("/bank/lines/{lid}/pay", response_model=BankLineOut)
def bank_pay(lid: int, body: BankPayIn, ctx: OrgCtx = Depends(accountant)):
    ln = banking.pay_document(ctx.db, ctx.org, lid, body.document_id, ctx.user.id)
    ctx.db.commit()
    return ln


@router.post("/bank/lines/{lid}/exclude", response_model=BankLineOut)
def bank_exclude(lid: int, ctx: OrgCtx = Depends(accountant)):
    ln = banking.exclude(ctx.db, ctx.org, lid, ctx.user.id)
    ctx.db.commit()
    return ln


@router.post("/bank/lines/{lid}/unmatch", response_model=BankLineOut)
def bank_unmatch(lid: int, ctx: OrgCtx = Depends(accountant)):
    ln = banking.unmatch(ctx.db, ctx.org, lid, ctx.user.id)
    ctx.db.commit()
    return ln


@router.post("/bank/auto-reconcile")
def bank_auto(account_id: int, ctx: OrgCtx = Depends(accountant)):
    r = banking.auto_reconcile(ctx.db, ctx.org, account_id, ctx.user.id)
    ctx.db.commit()
    return r


@router.get("/bank/rules", response_model=list[BankRuleOut])
def bank_rules(ctx: OrgCtx = Depends(viewer)):
    return ctx.db.execute(select(BankRule).where(BankRule.org_id == ctx.org.id)
                          .order_by(BankRule.priority, BankRule.id)).scalars().all()


@router.post("/bank/rules", response_model=BankRuleOut, status_code=201)
def bank_rule_create(body: BankRuleIn, ctx: OrgCtx = Depends(accountant)):
    a = ctx.db.get(Account, body.account_id)
    if not a or a.org_id != ctx.org.id or a.system_key in ("ar", "ap") or a.subtype in ("bank", "inventory"):
        raise LedgerError("Choose an income, expense or other account for the rule")
    if body.contact_id:
        c = ctx.db.get(Contact, body.contact_id)
        if not c or c.org_id != ctx.org.id:
            raise LedgerError("Contact not found")
    r = BankRule(org_id=ctx.org.id, **body.model_dump())
    ctx.db.add(r)
    ctx.db.commit()
    return r


@router.delete("/bank/rules/{rid}", status_code=204)
def bank_rule_delete(rid: int, ctx: OrgCtx = Depends(accountant)):
    r = ctx.db.get(BankRule, rid)
    if not r or r.org_id != ctx.org.id:
        raise HTTPException(404, "Rule not found")
    ctx.db.delete(r)
    ctx.db.commit()


@router.get("/reports/bank-reconciliation")
def r_bank_rec(account_id: int, as_of: date | None = None, statement_balance: Decimal | None = None,
               ctx: OrgCtx = Depends(viewer)):
    return banking.reconciliation(ctx.db, ctx.org, account_id, as_of or today(), statement_balance)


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


# ---------------- compliance ----------------
@router.get("/reports/gstr1")
def r_gstr1(period: str = Query(..., pattern=r"^\d{4}-\d{2}$"), ctx: OrgCtx = Depends(viewer)):
    return compliance.gstr1(ctx.db, ctx.org, period)


@router.get("/reports/gstr3b")
def r_gstr3b(period: str = Query(..., pattern=r"^\d{4}-\d{2}$"), ctx: OrgCtx = Depends(viewer)):
    return compliance.gstr3b(ctx.db, ctx.org, period)


@router.get("/invoices/{did}/einvoice")
def r_einvoice(did: int, ctx: OrgCtx = Depends(viewer)):
    d = ctx.db.get(Document, did)
    if not d or d.org_id != ctx.org.id:
        raise HTTPException(404, "Invoice not found")
    return compliance.einvoice_json(ctx.db, ctx.org, d)


def _invoice(ctx: OrgCtx, did: int) -> Document:
    d = ctx.db.get(Document, did)
    if not d or d.org_id != ctx.org.id or d.doc_type != "invoice":
        raise HTTPException(404, "Invoice not found")
    return d


@router.put("/invoices/{did}/transport", response_model=DocOut)
def set_transport(did: int, body: TransportIn, ctx: OrgCtx = Depends(accountant)):
    """E-way bill details can be added or changed after approval: they do not touch the ledger."""
    d = _invoice(ctx, did)
    if d.status == "void":
        raise LedgerError("This invoice is void")
    d.transport = docs.clean_transport(body.model_dump(mode="json"))
    audit(ctx.db, ctx.org.id, ctx.user.id, "transport", "invoice", d.id,
          {"vehicle": d.transport.get("vehicle_no"), "ewb": d.transport.get("ewb_no")})
    ctx.db.commit()
    return _doc_out(ctx, d)


@router.get("/invoices/{did}/ewaybill")
def r_ewaybill(did: int, ctx: OrgCtx = Depends(viewer)):
    return compliance.ewaybill_json(ctx.db, ctx.org, [_invoice(ctx, did)])


@router.get("/reports/ewaybill")
def r_ewaybill_register(start: date | None = None, end: date | None = None, ctx: OrgCtx = Depends(viewer)):
    end = end or today()
    return compliance.ewaybill_register(ctx.db, ctx.org, start or end.replace(day=1), end)


@router.get("/reports/ewaybill-json")
def r_ewaybill_bulk(ids: str = Query(..., pattern=r"^\d+(,\d+)*$"), ctx: OrgCtx = Depends(viewer)):
    return compliance.ewaybill_json(ctx.db, ctx.org, [_invoice(ctx, int(i)) for i in ids.split(",")[:500]])


@router.get("/reports/tcs")
def r_tcs(start: date | None = None, end: date | None = None, ctx: OrgCtx = Depends(viewer)):
    end = end or today()
    return compliance.tcs_report(ctx.db, ctx.org, start or end.replace(day=1), end)


@router.get("/reports/1099")
def r_1099(year: int = Query(..., ge=2000, le=2100), threshold: Decimal | None = None, ctx: OrgCtx = Depends(viewer)):
    return compliance.form_1099(ctx.db, ctx.org, year, threshold)


@router.get("/reports/cash-flow")
def r_cash_flow(start: date | None = None, end: date | None = None, ctx: OrgCtx = Depends(viewer)):
    end = end or today()
    return compliance.cash_flow(ctx.db, ctx.org, start or reports.fiscal_year_start(ctx.org, end), end)


@router.post("/year-end-close", response_model=JournalOut)
def close_year(fy_end: date, ctx: OrgCtx = Depends(admin)):
    je = compliance.year_end_close(ctx.db, ctx.org, fy_end, ctx.user.id)
    ctx.db.commit()
    ctx.db.refresh(je)
    return journal_out(je)
