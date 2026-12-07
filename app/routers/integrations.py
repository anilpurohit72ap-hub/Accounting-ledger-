"""Payment gateways, payment links and provider webhooks."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import OrgCtx, accountant, admin, viewer
from ..models import Document, Organization, PaymentGateway, PaymentLink
from ..schemas import GatewayIn
from ..services import payment_links as pl
from ..services.ledger import LedgerError

router = APIRouter(prefix="/api")


def _gw_out(org, g: PaymentGateway) -> dict:
    return {"provider": g.provider, "key_id": g.key_id, "deposit_account_id": g.deposit_account_id,
            "active": g.active, "webhook_url": pl.webhook_url(org, g.provider)}


@router.get("/orgs/{org_id}/payment-gateways")
def list_gateways(ctx: OrgCtx = Depends(viewer)):
    rows = ctx.db.execute(select(PaymentGateway).where(PaymentGateway.org_id == ctx.org.id)).scalars()
    return [_gw_out(ctx.org, g) for g in rows]


@router.put("/orgs/{org_id}/payment-gateways/{provider}")
def save_gateway(provider: str, body: GatewayIn, ctx: OrgCtx = Depends(admin)):
    if provider not in ("stripe", "razorpay"):
        raise HTTPException(404, "Unknown provider")
    g = pl.save_gateway(ctx.db, ctx.org, provider, body.secret_key, body.webhook_secret, body.key_id,
                        body.deposit_account_id, ctx.user.id)
    ctx.db.commit()
    return _gw_out(ctx.org, g)


@router.delete("/orgs/{org_id}/payment-gateways/{provider}", status_code=204)
def disable_gateway(provider: str, ctx: OrgCtx = Depends(admin)):
    g = ctx.db.execute(select(PaymentGateway).where(PaymentGateway.org_id == ctx.org.id,
                                                    PaymentGateway.provider == provider)).scalar_one_or_none()
    if g:
        g.active = False
        ctx.db.commit()


@router.post("/orgs/{org_id}/invoices/{did}/payment-link")
def create_payment_link(did: int, provider: str | None = None, ctx: OrgCtx = Depends(accountant)):
    d = ctx.db.get(Document, did)
    if not d or d.org_id != ctx.org.id or d.doc_type != "invoice":
        raise HTTPException(404, "Invoice not found")
    link = pl.create_link(ctx.db, ctx.org, d, provider, ctx.user.id)
    ctx.db.commit()
    return {"url": link.url, "provider": link.provider, "status": link.status}


@router.get("/orgs/{org_id}/invoices/{did}/payment-links")
def list_payment_links(did: int, ctx: OrgCtx = Depends(viewer)):
    rows = ctx.db.execute(select(PaymentLink).where(PaymentLink.org_id == ctx.org.id, PaymentLink.document_id == did)
                          .order_by(PaymentLink.id.desc())).scalars()
    return [{"id": r.id, "provider": r.provider, "url": r.url, "status": r.status, "created_at": r.created_at,
             "paid_at": r.paid_at} for r in rows]


@router.post("/webhooks/{provider}/{org_id}", include_in_schema=False)
async def webhook(provider: str, org_id: int, request: Request, db: Session = Depends(get_db)):
    if provider not in ("stripe", "razorpay"):
        raise HTTPException(404)
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(404)
    payload = await request.body()
    try:
        result = pl.handle_webhook(db, org, provider, payload, request.headers)
    except LedgerError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    return result
