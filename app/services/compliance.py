"""Statutory outputs: India GST (GSTR-1, GSTR-3B, e-invoice JSON), US 1099, cash flow, year-end close.

The JSON follows the GSTN offline-tool / IRP schema layouts. Portals change their schemas from
time to time, so validate the files in the official offline tool before filing.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Account, Contact, Document, JournalEntry, JournalLine, Organization, Payment
from ..money import convert, from_minor
from .ledger import Line, LedgerError, audit, post_entry

B2CL_LIMIT = 100_000_00  # inter-state B2C invoices above Rs 1 lakh are reported invoice-wise


def _period(period: str) -> tuple[date, date]:
    y, m = (int(x) for x in period.split("-"))
    start = date(y, m, 1)
    end = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1))
    return start, end


def _inr(d: Document, minor: int) -> float:
    return float(from_minor(convert(minor, d.exchange_rate)))


def _rate_groups(d: Document) -> dict[Decimal, dict]:
    """Taxable value and tax per GST rate for one document, in rupees."""
    groups: dict[Decimal, dict] = defaultdict(lambda: {"txval": 0, "iamt": 0, "camt": 0, "samt": 0})
    for ln in d.lines:
        tax = ln.tax_detail or {}
        cg, sg, ig = (sum(v for k, v in tax.items() if k.endswith(s)) for s in ("_cgst", "_sgst", "_igst"))
        rate = (Decimal(cg + sg + ig) * 100 / ln.amount).quantize(Decimal("0.01")) if ln.amount else Decimal(0)
        rate = min((Decimal(r) for r in ("0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28", "40")),
                   key=lambda r: abs(r - rate))
        g = groups[rate]
        g["txval"] += ln.amount
        g["camt"] += cg
        g["samt"] += sg
        g["iamt"] += ig
    return groups


def _items(d: Document) -> list[dict]:
    return [{"num": i, "itm_det": {"rt": float(rt), "txval": _inr(d, g["txval"]), "iamt": _inr(d, g["iamt"]),
                                   "camt": _inr(d, g["camt"]), "samt": _inr(d, g["samt"]), "csamt": 0}}
            for i, (rt, g) in enumerate(sorted(_rate_groups(d).items()), start=1)]


def _docs(db: Session, org: Organization, types: tuple, start: date, end: date) -> list[Document]:
    return db.execute(select(Document).where(
        Document.org_id == org.id, Document.doc_type.in_(types), Document.status.in_(("open", "partial", "paid")),
        Document.issue_date.between(start, end)).order_by(Document.issue_date, Document.number)).scalars().all()


def _require_india(org: Organization) -> None:
    if org.country != "IN":
        raise LedgerError("GST returns apply to Indian businesses")
    if not org.tax_id:
        raise LedgerError("Add your GSTIN in Settings first")


def gstr1(db: Session, org: Organization, period: str) -> dict:
    _require_india(org)
    start, end = _period(period)
    fmt = lambda d: d.strftime("%d-%m-%Y")  # noqa: E731
    b2b: dict[str, list] = defaultdict(list)
    b2cl: dict[str, list] = defaultdict(list)
    b2cs: dict[tuple, dict] = defaultdict(lambda: {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0})
    exp: dict[str, list] = defaultdict(list)
    cdnr: dict[str, list] = defaultdict(list)
    cdnur: list = []
    hsn: dict[tuple, dict] = defaultdict(lambda: {"qty": 0.0, "val": 0.0, "txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0})
    for d in _docs(db, org, ("invoice", "credit_note"), start, end):
        c: Contact = d.contact
        pos = d.place_of_supply or org.state_code
        inter = pos != org.state_code
        sign = 1 if d.doc_type == "invoice" else -1
        for ln in d.lines:
            tax = ln.tax_detail or {}
            key = (ln.hsn_sac or "NA", (ln.unit or "OTH").upper()[:3], "B2B" if c.tax_id else "B2C")
            h = hsn[key]
            h["qty"] += sign * float(ln.quantity)
            h["txval"] += sign * _inr(d, ln.amount)
            h["val"] += sign * _inr(d, ln.amount + ln.tax_amount)
            for k, f in (("_igst", "iamt"), ("_cgst", "camt"), ("_sgst", "samt")):
                h[f] += sign * _inr(d, sum(v for t, v in tax.items() if t.endswith(k)))
        val = float(from_minor(d.total_base))
        if d.doc_type == "credit_note":
            orig = db.get(Document, d.original_id) if d.original_id else None
            note = {"ntty": "C", "nt_num": d.number, "nt_dt": fmt(d.issue_date), "val": val, "pos": pos,
                    "rchrg": "N", "inv_typ": "R", "itms": _items(d)}
            if orig is not None:
                note.update({"inum": orig.number, "idt": fmt(orig.issue_date)})
            if c.tax_id:
                cdnr[c.tax_id].append(note)
            elif c.country != "IN":
                cdnur.append({**note, "typ": "EXPWP" if d.tax_total else "EXPWOP"})
            else:
                for rt, g in _rate_groups(d).items():  # unregistered domestic credits net off B2C small
                    agg = b2cs[("INTER" if inter else "INTRA", pos, float(rt))]
                    for f in ("txval", "iamt", "camt", "samt"):
                        agg[f] -= _inr(d, g[f])
            continue
        inv = {"inum": d.number, "idt": fmt(d.issue_date), "val": val, "pos": pos, "rchrg": "N", "inv_typ": "R",
               "itms": _items(d)}
        if c.country != "IN":
            exp["WPAY" if d.tax_total else "WOPAY"].append(
                {"inum": d.number, "idt": fmt(d.issue_date), "val": val,
                 "itms": [{"rt": i["itm_det"]["rt"], "txval": i["itm_det"]["txval"], "iamt": i["itm_det"]["iamt"],
                           "csamt": 0} for i in inv["itms"]]})
        elif c.tax_id:
            b2b[c.tax_id].append(inv)
        elif inter and d.total_base > B2CL_LIMIT:
            b2cl[pos].append({k: v for k, v in inv.items() if k not in ("rchrg", "inv_typ", "pos")})
        else:
            for rt, g in _rate_groups(d).items():
                agg = b2cs[("INTER" if inter else "INTRA", pos, float(rt))]
                for f in ("txval", "iamt", "camt", "samt"):
                    agg[f] += _inr(d, g[f])
    r2 = lambda x: round(x, 2)  # noqa: E731
    out = {
        "gstin": org.tax_id, "fp": f"{start.month:02d}{start.year}", "version": "GST3.2", "hash": "hash",
        "b2b": [{"ctin": k, "inv": v} for k, v in b2b.items()],
        "b2cl": [{"pos": k, "inv": v} for k, v in b2cl.items()],
        "b2cs": [{"sply_ty": st, "pos": pos, "typ": "OE", "rt": rt, **{k: r2(v) for k, v in g.items()}, "csamt": 0}
                 for (st, pos, rt), g in b2cs.items()],
        "exp": [{"exp_typ": k, "inv": v} for k, v in exp.items()],
        "cdnr": [{"ctin": k, "nt": v} for k, v in cdnr.items()],
        "cdnur": cdnur,
        "hsn": {"data": [{"num": i, "hsn_sc": h, "uqc": u, "user_desc": t, **{k: r2(v) for k, v in g.items()}, "csamt": 0}
                         for i, ((h, u, t), g) in enumerate(sorted(hsn.items()), start=1)]},
    }
    return {k: v for k, v in out.items() if v not in ([], {"data": []})}


def gstr3b(db: Session, org: Organization, period: str) -> dict:
    _require_india(org)
    start, end = _period(period)
    out = {"taxable": defaultdict(int), "zero_rated": defaultdict(int), "nil_exempt": defaultdict(int)}
    itc = defaultdict(int)
    for d in _docs(db, org, ("invoice", "credit_note", "bill", "debit_note"), start, end):
        sales = d.doc_type in ("invoice", "credit_note")
        sign = 1 if d.doc_type in ("invoice", "bill") else -1
        for ln in d.lines:
            tax = ln.tax_detail or {}
            parts = {f: convert(sum(v for k, v in tax.items() if k.endswith(s)), d.exchange_rate)
                     for f, s in (("igst", "_igst"), ("cgst", "_cgst"), ("sgst", "_sgst"))}
            if not sales:
                for f, v in parts.items():
                    itc[f] += sign * v
                continue
            head = "zero_rated" if d.contact.country != "IN" else ("taxable" if ln.tax_amount else "nil_exempt")
            out[head]["txval"] += sign * convert(ln.amount, d.exchange_rate)
            for f, v in parts.items():
                out[head][f] += sign * v
    liability = {f: out["taxable"][f] + out["zero_rated"][f] for f in ("igst", "cgst", "sgst")}
    credit = {f: max(itc[f], 0) for f in ("igst", "cgst", "sgst")}
    # Set-off order (CGST Act s.49, 49A, 49B): IGST credit -> IGST, then CGST, then SGST;
    # CGST credit -> CGST, then IGST; SGST credit -> SGST, then IGST. CGST and SGST never cross.
    due = dict(liability)

    def use(src: str, dst: str):
        n = min(credit[src], due[dst])
        credit[src] -= n
        due[dst] -= n
    for dst in ("igst", "cgst", "sgst"):
        use("igst", dst)
    use("cgst", "cgst"); use("cgst", "igst")  # noqa: E702
    use("sgst", "sgst"); use("sgst", "igst")  # noqa: E702
    m = lambda d: {k: from_minor(v) for k, v in d.items()}  # noqa: E731
    return {"period": period, "gstin": org.tax_id,
            "3.1(a) outward taxable supplies": m(out["taxable"]),
            "3.1(b) zero-rated (exports)": m(out["zero_rated"]),
            "3.1(c) nil-rated / exempt": m(out["nil_exempt"]),
            "4(A)(5) eligible ITC": m(itc), "tax_liability": m(liability),
            "cash_payable": m(due), "itc_carried_forward": m(credit),
            "note": "Credit notes and debit notes are netted into the month they are issued. "
                    "Reverse-charge and blocked credits are not yet tracked."}


def einvoice_json(db: Session, org: Organization, d: Document) -> dict:
    """IRN schema v1.1 payload for the Invoice Registration Portal (upload via the IRP or a GSP)."""
    _require_india(org)
    if d.doc_type not in ("invoice", "credit_note") or d.status in ("draft", "void"):
        raise LedgerError("E-invoices are generated for approved invoices and credit notes")
    c = d.contact
    export = c.country != "IN"
    if not export and not c.tax_id:
        raise LedgerError("E-invoicing covers B2B and export supplies; this customer has no GSTIN")
    missing = [f for f, v in (("business address", org.address), ("business city", org.city),
                              ("business PIN code", org.postal_code)) if not v]
    if not export:
        missing += [f for f, v in (("customer address", c.address), ("customer city", c.city),
                                   ("customer PIN code", c.postal_code)) if not v]
    if missing:
        raise LedgerError("Missing for e-invoice: " + ", ".join(missing))
    fmt = d.issue_date.strftime("%d/%m/%Y")
    inr = lambda minor: float(from_minor(convert(minor, d.exchange_rate)))  # noqa: E731
    items, tot = [], defaultdict(float)
    for ln in d.lines:
        tax = ln.tax_detail or {}
        cg, sg, ig = (inr(sum(v for k, v in tax.items() if k.endswith(s))) for s in ("_cgst", "_sgst", "_igst"))
        ass = inr(ln.amount)
        rate = round((cg + sg + ig) * 100 / ass, 2) if ass else 0
        items.append({"SlNo": str(ln.position), "PrdDesc": ln.description[:300],
                      "IsServc": "Y" if (ln.hsn_sac or "").startswith("99") else "N", "HsnCd": ln.hsn_sac or "",
                      "Qty": float(ln.quantity), "Unit": (ln.unit or "OTH").upper()[:8],
                      "UnitPrice": round(ass / float(ln.quantity), 3), "TotAmt": ass, "AssAmt": ass, "GstRt": rate,
                      "IgstAmt": ig, "CgstAmt": cg, "SgstAmt": sg, "TotItemVal": round(ass + cg + sg + ig, 2)})
        for k, v in (("AssVal", ass), ("CgstVal", cg), ("SgstVal", sg), ("IgstVal", ig)):
            tot[k] += v
    if any(not i["HsnCd"] for i in items):
        raise LedgerError("Every line needs an HSN/SAC code for e-invoicing")
    sup = "EXPWP" if export and d.tax_total else "EXPWOP" if export else "B2B"
    buyer = ({"Gstin": "URP", "LglNm": c.name, "Pos": "96", "Addr1": (c.address or "Overseas")[:100],
              "Loc": c.city or "Overseas", "Pin": 999999, "Stcd": "96"} if export else
             {"Gstin": c.tax_id, "LglNm": c.name, "Pos": d.place_of_supply, "Addr1": c.address[:100],
              "Loc": c.city, "Pin": int(c.postal_code), "Stcd": c.tax_id[:2]})
    return {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": sup, "RegRev": "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "INV" if d.doc_type == "invoice" else "CRN", "No": d.number, "Dt": fmt},
        "SellerDtls": {"Gstin": org.tax_id, "LglNm": org.name, "Addr1": org.address[:100], "Loc": org.city,
                       "Pin": int(org.postal_code), "Stcd": org.tax_id[:2],
                       **({"Em": org.email} if org.email else {}), **({"Ph": org.phone} if org.phone else {})},
        "BuyerDtls": buyer,
        "ItemList": items,
        "ValDtls": {**{k: round(v, 2) for k, v in tot.items()}, "RndOffAmt": inr(d.round_off),
                    "TotInvVal": float(from_minor(d.total_base))},
        **({"ExpDtls": {"CntCode": c.country, "ForCur": d.currency}} if export else {}),
    }


# ------------------------------------------------------------------ United States
def form_1099(db: Session, org: Organization, year: int, threshold: Decimal | None = None) -> dict:
    """Payments to vendors marked as 1099 contractors in a calendar year. Card and third-party
    network payments are excluded because the processor reports them (Form 1099-K)."""
    if org.country != "US":
        raise LedgerError("Form 1099 applies to US businesses")
    threshold = threshold if threshold is not None else (Decimal(2000) if year >= 2026 else Decimal(600))
    rows = db.execute(
        select(Contact, func.coalesce(func.sum(Payment.amount), 0))
        .join(Document, Document.contact_id == Contact.id).join(Payment, Payment.document_id == Document.id)
        .where(Contact.org_id == org.id, Contact.is_1099.is_(True), Document.doc_type == "bill",
               Payment.status == "posted", Payment.date.between(date(year, 1, 1), date(year, 12, 31)),
               func.coalesce(Payment.method, "").not_in(("Card", "PayPal", "Stripe")))
        .group_by(Contact.id)).all()
    out = [{"contact_id": c.id, "name": c.name, "tin": c.tax_id, "address": c.address,
            "total_paid": from_minor(int(t)), "file_1099_nec": from_minor(int(t)) >= threshold,
            "missing_tin": not c.tax_id} for c, t in rows]
    return {"year": year, "threshold": threshold, "rows": sorted(out, key=lambda r: -r["total_paid"]),
            "note": "Check the current IRS threshold and whether each vendor is a corporation (usually exempt)."}


# ------------------------------------------------------------------ cash flow & closing
def _period_sums(db: Session, org: Organization, start: date, end: date) -> dict[int, int]:
    rows = db.execute(select(JournalLine.account_id, func.sum(JournalLine.debit - JournalLine.credit))
                      .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                      .where(JournalEntry.org_id == org.id, JournalEntry.date.between(start, end),
                             JournalEntry.source_type != "year_end")
                      .group_by(JournalLine.account_id)).all()
    return {a: int(v) for a, v in rows}


def cash_flow(db: Session, org: Organization, start: date, end: date) -> dict:
    """Indirect method. Every non-cash account is classified, so the three sections always add
    up to the change in cash and bank balances."""
    sums = _period_sums(db, org, start, end)
    accts = db.execute(select(Account).where(Account.org_id == org.id).order_by(Account.code)).scalars().all()
    net_profit, cash_change = 0, 0
    op, inv, fin = [], [], []
    for a in accts:
        delta = sums.get(a.id, 0)  # + = debit movement
        if not delta:
            continue
        if a.type in ("income", "expense"):
            net_profit -= delta
            continue
        if a.subtype == "bank":
            cash_change += delta
            continue
        row = {"account_id": a.id, "code": a.code, "name": a.name, "amount": from_minor(-delta)}
        if a.subtype == "fixed" and "depreciation" not in a.name.lower():
            inv.append(row)
        elif a.type == "equity" or a.subtype == "loan":
            fin.append(row)
        else:
            op.append(row)  # receivables, payables, stock, taxes, accumulated depreciation...
    total = lambda rows: sum(r["amount"] for r in rows)  # noqa: E731
    operating = from_minor(net_profit) + total(op)
    return {"start": start, "end": end, "net_profit": from_minor(net_profit),
            "operating_adjustments": op, "net_cash_from_operating": operating,
            "investing": inv, "net_cash_from_investing": total(inv),
            "financing": fin, "net_cash_from_financing": total(fin),
            "net_change_in_cash": from_minor(cash_change),
            "balanced": operating + total(inv) + total(fin) == from_minor(cash_change)}


def year_end_close(db: Session, org: Organization, fy_end: date, user_id: int) -> JournalEntry:
    """Move the year's profit or loss into retained earnings and lock the year."""
    from .ledger import system_account
    from .reports import fiscal_year_start
    if fiscal_year_start(org, fy_end + timedelta(days=1)) != fy_end + timedelta(days=1):
        raise LedgerError(f"{fy_end} is not the last day of a financial year")
    fy_start = fiscal_year_start(org, fy_end)
    done = db.execute(select(JournalEntry.id).where(
        JournalEntry.org_id == org.id, JournalEntry.source_type == "year_end", JournalEntry.date == fy_end,
        JournalEntry.reversed_by_id.is_(None), JournalEntry.reverses_id.is_(None))).first()
    if done:
        raise LedgerError("This financial year is already closed")
    sums = _period_sums(db, org, fy_start, fy_end)
    lines, net = [], 0
    for a in db.execute(select(Account).where(Account.org_id == org.id, Account.type.in_(("income", "expense")))).scalars():
        v = sums.get(a.id, 0)
        if v:
            lines.append(Line(a.id, debit=-v if v < 0 else 0, credit=v if v > 0 else 0))
            net += v
    if not lines:
        raise LedgerError("No income or expenses to close for this year")
    re_acct = system_account(db, org.id, "retained_earnings").id
    lines.append(Line(re_acct, debit=net if net > 0 else 0, credit=-net if net < 0 else 0))
    previous_lock = org.lock_date
    if previous_lock and previous_lock >= fy_end:
        org.lock_date = fy_end - timedelta(days=1)  # allow the closing entry itself, then re-lock below
    entry = post_entry(db, org, entry_date=fy_end, lines=lines, user_id=user_id, source_type="year_end",
                       memo=f"Year-end close {fy_start} to {fy_end}")
    org.lock_date = max(previous_lock or fy_end, fy_end)
    audit(db, org.id, user_id, "year_end_close", "organization", org.id, {"fy_end": str(fy_end), "journal": entry.number})
    return entry
