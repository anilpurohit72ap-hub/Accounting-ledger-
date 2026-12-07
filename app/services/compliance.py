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
from .documents import TRANSPORT_MODES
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
                    "rchrg": "Y" if d.reverse_charge else "N", "inv_typ": "R", "itms": _items(d)}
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
        inv = {"inum": d.number, "idt": fmt(d.issue_date), "val": val, "pos": pos,
               "rchrg": "Y" if d.reverse_charge else "N", "inv_typ": "R",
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
    """GSTR-3B summary. Reverse-charge tax (3.1(d)) must be paid in cash: input tax credit can
    only be used against forward-charge tax, in the order set by CGST Act s.49, 49A and 49B."""
    _require_india(org)
    start, end = _period(period)
    blank = lambda: defaultdict(int, txval=0, igst=0, cgst=0, sgst=0)  # noqa: E731
    out = {"taxable": blank(), "zero_rated": blank(), "nil_exempt": blank(), "recipient_pays": blank(),
           "inward_rcm": blank()}
    itc, itc_rcm = (defaultdict(int, igst=0, cgst=0, sgst=0) for _ in range(2))
    for d in _docs(db, org, ("invoice", "credit_note", "bill", "debit_note"), start, end):
        sales = d.doc_type in ("invoice", "credit_note")
        sign = 1 if d.doc_type in ("invoice", "bill") else -1
        for ln in d.lines:
            tax = ln.tax_detail or {}
            parts = {f: convert(sum(v for k, v in tax.items() if k.endswith(s)), d.exchange_rate)
                     for f, s in (("igst", "_igst"), ("cgst", "_cgst"), ("sgst", "_sgst"))}
            if not sales:
                if d.reverse_charge:  # we owe this tax (3.1(d)) and may claim it as credit (4(A)(3))
                    out["inward_rcm"]["txval"] += sign * convert(ln.amount, d.exchange_rate)
                for f, v in parts.items():
                    if d.reverse_charge:
                        out["inward_rcm"][f] += sign * v
                        itc_rcm[f] += sign * v
                    else:
                        itc[f] += sign * v
                continue
            if d.reverse_charge:
                head = "recipient_pays"  # the customer reports and pays this tax
            else:
                head = "zero_rated" if d.contact.country != "IN" else ("taxable" if ln.tax_amount else "nil_exempt")
            out[head]["txval"] += sign * convert(ln.amount, d.exchange_rate)
            for f, v in parts.items():
                out[head][f] += sign * v
    forward = {f: out["taxable"][f] + out["zero_rated"][f] for f in ("igst", "cgst", "sgst")}
    rcm = {f: out["inward_rcm"][f] for f in ("igst", "cgst", "sgst")}
    credit = {f: max(itc[f] + itc_rcm[f], 0) for f in ("igst", "cgst", "sgst")}
    due = dict(forward)

    def use(src: str, dst: str):
        n = min(credit[src], due[dst])
        credit[src] -= n
        due[dst] -= n
    for dst in ("igst", "cgst", "sgst"):
        use("igst", dst)
    use("cgst", "cgst"); use("cgst", "igst")  # noqa: E702
    use("sgst", "sgst"); use("sgst", "igst")  # noqa: E702
    cash = {f: due[f] + max(rcm[f], 0) for f in due}
    m = lambda d: {k: from_minor(v) for k, v in d.items()}  # noqa: E731
    return {"period": period, "gstin": org.tax_id,
            "3.1(a) outward taxable supplies": m(out["taxable"]),
            "3.1(b) zero-rated (exports)": m(out["zero_rated"]),
            "3.1(c) nil-rated / exempt": m(out["nil_exempt"]),
            "3.1(d) inward supplies liable to reverse charge": m(out["inward_rcm"]),
            "outward supplies where the recipient pays (reverse charge)": m(out["recipient_pays"]),
            "4(A)(3) ITC on reverse-charge supplies": m(itc_rcm),
            "4(A)(5) eligible ITC": m(itc),
            "tax_liability": m({f: forward[f] + rcm[f] for f in forward}),
            "cash_payable": m(cash), "itc_carried_forward": m(credit),
            "note": "Reverse-charge tax (3.1(d)) cannot be paid from credit: it is included in cash payable. "
                    "Credit for it (4(A)(3)) is claimed in the same return and set off against other tax. "
                    "Credit and debit notes are netted into the month they are issued. "
                    "Blocked credits (s.17(5)) are not tracked: reduce them by hand."}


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
        "TranDtls": {"TaxSch": "GST", "SupTyp": sup, "RegRev": "Y" if d.reverse_charge else "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "INV" if d.doc_type == "invoice" else "CRN", "No": d.number, "Dt": fmt},
        "SellerDtls": {"Gstin": org.tax_id, "LglNm": org.name, "Addr1": org.address[:100], "Loc": org.city,
                       "Pin": int(org.postal_code), "Stcd": org.tax_id[:2],
                       **({"Em": org.email} if org.email else {}), **({"Ph": org.phone} if org.phone else {})},
        "BuyerDtls": buyer,
        "ItemList": items,
        "ValDtls": {**{k: round(v, 2) for k, v in tot.items()}, "OthChrg": inr(d.tcs_amount or 0),
                    "RndOffAmt": inr(d.round_off),
                    # IRP checks: items (with tax, even under reverse charge) + other charges + round off
                    "TotInvVal": round(sum(tot.values()) + inr(d.tcs_amount or 0) + inr(d.round_off), 2)},
        **({"ExpDtls": {"CntCode": c.country, "ForCur": d.currency}} if export else {}),
        **({"EwbDtls": _ewb_part_b(d.transport)} if d.transport and d.transport.get("distance_km") is not None else {}),
    }


def _ewb_part_b(t: dict) -> dict:
    out = {"Distance": t["distance_km"], "TransMode": TRANSPORT_MODES[t.get("mode") or "road"]}
    if t.get("transporter_id"):
        out["TransId"] = t["transporter_id"]
    if t.get("transporter_name"):
        out["TransName"] = t["transporter_name"]
    if t.get("vehicle_no"):
        out.update({"VehNo": t["vehicle_no"], "VehType": "O" if t.get("vehicle_type") == "odc" else "R"})
    if t.get("doc_no"):
        out["TransDocNo"] = t["doc_no"]
    if t.get("doc_date"):
        out["TransDocDt"] = date.fromisoformat(t["doc_date"]).strftime("%d/%m/%Y")
    return out


# ------------------------------------------------------------------ e-way bills
EWB_LIMIT = 50_000_00  # consignment value above Rs 50,000 needs an e-way bill (some states set other limits)


def _is_goods(d: Document) -> bool:
    return any(not (ln.hsn_sac or "").startswith("99") for ln in d.lines)


def ewaybill_needed(d: Document) -> bool:
    """Goods movement worth more than Rs 50,000 (value of goods including tax, excluding services)."""
    goods = sum(convert(ln.amount + ln.tax_amount, d.exchange_rate) for ln in d.lines
                if not (ln.hsn_sac or "").startswith("99"))
    return d.doc_type == "invoice" and d.status not in ("draft", "void") and goods > EWB_LIMIT


def _pin(v: str | None, what: str) -> int:
    v = (v or "").strip()
    if not (v.isdigit() and len(v) == 6):
        raise LedgerError(f"Add a 6-digit PIN code for {what}")
    return int(v)


def _ewb_bill(org: Organization, d: Document) -> dict:
    t = d.transport or {}
    c = d.contact
    export = c.country != "IN"
    if t.get("distance_km") is None:
        raise LedgerError(f"{d.number}: add the transport distance")
    if not (t.get("vehicle_no") or t.get("transporter_id")):
        raise LedgerError(f"{d.number}: add a vehicle number, or the transporter ID if they will add it")
    missing_hsn = [ln.position for ln in d.lines if not ln.hsn_sac]
    if missing_hsn:
        raise LedgerError(f"{d.number}: every line needs an HSN code (lines {missing_hsn})")
    inr = lambda minor: round(float(from_minor(convert(minor, d.exchange_rate))), 2)  # noqa: E731
    items, tot = [], defaultdict(float)
    for ln in d.lines:
        tax = ln.tax_detail or {}
        cg, sg, ig = (inr(sum(v for k, v in tax.items() if k.endswith(x))) for x in ("_cgst", "_sgst", "_igst"))
        txv = inr(ln.amount)
        pct = lambda a: round(a * 100 / txv, 3) if txv else 0  # noqa: E731
        items.append({"itemNo": ln.position, "productName": ln.description[:100], "productDesc": ln.description[:100],
                      "hsnCode": int(ln.hsn_sac[:8]) if ln.hsn_sac[:8].isdigit() else ln.hsn_sac,
                      "quantity": float(ln.quantity), "qtyUnit": (ln.unit or "OTH").upper()[:3],
                      "taxableAmount": txv, "cgstRate": pct(cg), "sgstRate": pct(sg), "igstRate": pct(ig),
                      "cessRate": 0, "cessNonAdvol": 0})
        for k, v in (("totalValue", txv), ("cgstValue", cg), ("sgstValue", sg), ("igstValue", ig)):
            tot[k] += v
    other = inr((d.tcs_amount or 0) + d.round_off)
    to_state = 99 if export else int((d.place_of_supply or c.state_code or org.state_code))
    fmt = lambda x: date.fromisoformat(x).strftime("%d/%m/%Y") if x else ""  # noqa: E731
    return {
        "userGstin": org.tax_id, "supplyType": "O", "subSupplyType": 3 if export else 1, "subSupplyDesc": "",
        "docType": "INV", "docNo": d.number, "docDate": d.issue_date.strftime("%d/%m/%Y"),
        "fromGstin": org.tax_id, "fromTrdName": org.name, "fromAddr1": (org.address or "")[:120], "fromAddr2": "",
        "fromPlace": (org.city or "")[:50], "fromPincode": _pin(org.postal_code, "your business (Settings)"),
        "fromStateCode": int(org.state_code), "actFromStateCode": int(org.state_code),
        "toGstin": c.tax_id if c.tax_id and not export else "URP", "toTrdName": c.name,
        "toAddr1": (c.address or "")[:120], "toAddr2": "", "toPlace": (c.city or "")[:50],
        "toPincode": 999999 if export else _pin(c.postal_code, c.name),
        "toStateCode": to_state, "actToStateCode": to_state,
        "transactionType": 1,
        **{k: round(v, 2) for k, v in tot.items()}, "cessValue": 0, "cessNonAdvolValue": 0,
        "otherValue": other, "totInvValue": round(sum(tot.values()) + other, 2),
        "transMode": TRANSPORT_MODES[t.get("mode") or "road"], "transDistance": str(t["distance_km"]),
        "transporterName": t.get("transporter_name") or "", "transporterId": t.get("transporter_id") or "",
        "transDocNo": t.get("doc_no") or "", "transDocDate": fmt(t.get("doc_date")),
        "vehicleNo": t.get("vehicle_no") or "", "vehicleType": "O" if t.get("vehicle_type") == "odc" else "R",
        "itemList": items,
    }


def ewaybill_json(db: Session, org: Organization, docs_: list[Document]) -> dict:
    """Bulk-upload file for the e-way bill portal (ewaybillgst.gov.in > e-Way Bill > Generate Bulk)."""
    _require_india(org)
    for d in docs_:
        if d.doc_type != "invoice" or d.status in ("draft", "void"):
            raise LedgerError(f"{d.number}: e-way bills are prepared for approved invoices")
        if not _is_goods(d):
            raise LedgerError(f"{d.number}: has only services (SAC 99...); no e-way bill is needed")
    return {"version": "1.0.0621", "billLists": [_ewb_bill(org, d) for d in docs_]}


def ewaybill_register(db: Session, org: Organization, start: date, end: date) -> dict:
    """Invoices in the period that move goods, with whether each needs and has an e-way bill."""
    _require_india(org)
    rows = []
    for d in _docs(db, org, ("invoice",), start, end):
        if not _is_goods(d):
            continue
        t = d.transport or {}
        needed = ewaybill_needed(d)
        try:
            _ewb_bill(org, d)
            ready, problem = True, None
        except LedgerError as e:
            ready, problem = False, str(e).removeprefix(f"{d.number}: ")
        rows.append({"document_id": d.id, "number": d.number, "date": d.issue_date, "customer": d.contact.name,
                     "value": from_minor(d.total_base), "needed": needed, "details_ready": ready,
                     "ewb_no": t.get("ewb_no"), "vehicle_no": t.get("vehicle_no"), "problem": problem,
                     "status": "generated" if t.get("ewb_no") else ("ready" if ready else "details missing")
                     if needed else "not required"})
    return {"start": start, "end": end, "limit": from_minor(EWB_LIMIT), "rows": rows,
            "note": "The limit is Rs 50,000 in most states; some states set different limits for movement "
                    "within the state. Upload the file on the e-way bill portal, then record the number here."}


# ------------------------------------------------------------------ TCS
def tcs_report(db: Session, org: Organization, start: date, end: date) -> dict:
    """Income-tax TCS collected on sales (for Form 27EQ and the challan due by the 7th of the
    next month), TCS paid on purchases, and GST TCS deducted by e-commerce operators (both claimable)."""
    if org.country != "IN":
        raise LedgerError("TCS applies to Indian businesses")
    pan = lambda c: c.tax_id[2:12] if c.tax_id and len(c.tax_id) == 15 else None  # noqa: E731
    collected, paid = [], []
    for d in _docs(db, org, ("invoice", "bill"), start, end):
        if not d.tcs_amount:
            continue
        row = {"document_id": d.id, "doc_type": d.doc_type, "number": d.number, "date": d.issue_date,
               "party": d.contact.name, "pan": pan(d.contact), "section": d.tcs_section, "rate": d.tcs_rate,
               "amount": from_minor(convert(d.total - d.tcs_amount - d.round_off, d.exchange_rate)),
               "tcs": from_minor(convert(d.tcs_amount, d.exchange_rate))}
        (collected if d.doc_type == "invoice" else paid).append(row)
    gst_tcs = db.execute(select(Payment, Document).join(Document, Document.id == Payment.document_id).where(
        Payment.org_id == org.id, Payment.status == "posted", Payment.tcs_amount > 0,
        Payment.date.between(start, end)).order_by(Payment.date)).all()
    gst_rows = [{"payment": p.number, "date": p.date, "operator": d.contact.name, "gstin": d.contact.tax_id,
                 "invoice": d.number, "tcs": from_minor(convert(p.tcs_amount, p.exchange_rate))} for p, d in gst_tcs]
    by_section: dict[str, Decimal] = defaultdict(Decimal)
    for r in collected:
        by_section[r["section"] or "-"] += r["tcs"]
    return {"start": start, "end": end, "collected": collected, "total_collected": sum((r["tcs"] for r in collected), Decimal(0)),
            "by_section": dict(by_section), "missing_pan": [r["party"] for r in collected if not r["pan"]],
            "paid": paid, "total_paid": sum((r["tcs"] for r in paid), Decimal(0)),
            "gst_tcs": gst_rows, "total_gst_tcs": sum((r["tcs"] for r in gst_rows), Decimal(0)),
            "note": "Deposit TCS collected by the 7th of the next month and file Form 27EQ each quarter. "
                    "Where the buyer has no PAN, a higher rate applies (s.206CC). GST TCS deducted by "
                    "e-commerce operators appears in your electronic cash ledger after they file GSTR-8."}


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
