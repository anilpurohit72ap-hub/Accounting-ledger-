"""Auth, organizations, members, accounts, tax rates, contacts, metadata."""
import html
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import OrgCtx, accountant, admin, get_current_user, viewer
from ..models import Account, AuditLog, LoginFailure, PasswordReset, Contact, JournalEntry, JournalLine, Membership, Organization, TaxRate, User
from ..money import from_minor
from ..schemas import (
    AccountIn, AccountOut, AccountUpdate, ChangePasswordIn, ContactIn, ContactOut, ForgotIn, LoginIn, OtpIn, ResetIn,
    TwoFaDisableIn, MemberIn, MemberOut,
    OrgCreate, OrgOut, OrgUpdate, RegisterIn, TaxRateIn, TaxRateOut, TokenOut, UserOut,
)
from ..security import create_token, hash_password, verify_password
from ..services.crypto import decrypt, encrypt, new_recovery_codes, new_totp_secret, otpauth_uri, sha256, verify_totp
from ..services.email import send as send_email
from ..services.ledger import audit
from ..services.localization import (TCS_SECTIONS, TDS_SECTIONS, 
    COA, CURRENCIES, DEFAULT_TAX_RATES, STATES, SUPPORTED_COUNTRIES, TAX_KIND_FOR_COUNTRY, validate_tax_id,
)

router = APIRouter(prefix="/api")


# ---------------- meta ----------------
@router.get("/meta")
def meta():
    return {"countries": SUPPORTED_COUNTRIES, "states": STATES, "currencies": CURRENCIES,
            "tds_sections": {k: {"name": n, "rate": str(r)} for k, (n, r) in TDS_SECTIONS.items()},
            "tcs_sections": {k: {"name": n, "rate": str(r)} for k, (n, r) in TCS_SECTIONS.items()}}


# ---------------- auth ----------------
@router.post("/auth/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.execute(select(User).where(User.email == email)).scalar_one_or_none():
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=email, name=body.name, password_hash=hash_password(body.password), token_version=0)
    db.add(user)
    db.commit()
    return TokenOut(access_token=create_token(user.id, 0), user=UserOut.model_validate(user))


MAX_FAILURES, FAILURE_WINDOW = 5, timedelta(minutes=15)


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    email = body.email.lower()
    since = datetime.now(timezone.utc) - FAILURE_WINDOW
    recent = db.execute(select(func.count()).select_from(LoginFailure).where(
        LoginFailure.email == email, LoginFailure.at >= since)).scalar_one()
    if recent >= MAX_FAILURES:
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes or reset your password.")

    def fail(detail: str = "Invalid email or password"):
        db.add(LoginFailure(email=email, ip=request.client.host if request.client else None))
        db.commit()
        raise HTTPException(401, detail)

    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if not user or not verify_password(body.password, user.password_hash):
        fail()
    if user.totp_enabled:
        if not body.otp:
            raise HTTPException(401, "otp_required")
        step = verify_totp(decrypt(user.totp_secret), body.otp, user.totp_last_step)
        if step is not None:
            user.totp_last_step = step
        elif sha256(body.otp.strip().lower()) in (user.recovery_codes or []):
            user.recovery_codes = [c for c in user.recovery_codes if c != sha256(body.otp.strip().lower())]
        else:
            fail("Invalid authentication code")
    db.execute(delete(LoginFailure).where(LoginFailure.email == email))
    db.commit()
    return TokenOut(access_token=create_token(user.id, user.token_version), user=UserOut.model_validate(user))


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/auth/forgot")
def forgot_password(body: ForgotIn, db: Session = Depends(get_db)):
    """Always answers the same way so it cannot be used to discover registered emails."""
    user = db.execute(select(User).where(User.email == body.email.lower())).scalar_one_or_none()
    if user:
        token = secrets.token_urlsafe(32)
        db.add(PasswordReset(user_id=user.id, token_hash=sha256(token),
                             expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
        db.commit()
        link = f"{os.getenv('APP_URL', 'http://localhost:8000')}/#/reset?token={token}"
        send_email(user.email, "Reset your Ledger password",
                   f"<p>Hello {html.escape(user.name)},</p><p><a href='{link}'>Choose a new password</a>. "
                   "The link works once, for one hour. If you did not ask for this, ignore this email.</p>",
                   f"Choose a new password: {link}\nThe link works once, for one hour.")
    return {"detail": "If that email has an account, a reset link is on its way."}


@router.post("/auth/reset")
def reset_password(body: ResetIn, db: Session = Depends(get_db)):
    pr = db.execute(select(PasswordReset).where(PasswordReset.token_hash == sha256(body.token))
                    .with_for_update()).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if not pr or pr.used_at or _aware(pr.expires_at) < now:
        raise HTTPException(400, "This reset link is invalid or has expired")
    user = db.get(User, pr.user_id)
    user.password_hash = hash_password(body.password)
    user.token_version += 1  # sign out everywhere
    pr.used_at = now
    db.execute(delete(LoginFailure).where(LoginFailure.email == user.email))
    db.commit()
    return {"detail": "Password changed. Please sign in."}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes


@router.post("/auth/change-password", response_model=TokenOut)
def change_password(body: ChangePasswordIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is wrong")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    db.commit()
    return TokenOut(access_token=create_token(user.id, user.token_version), user=UserOut.model_validate(user))


@router.post("/auth/logout-all")
def logout_all(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.token_version += 1
    db.commit()
    return {"detail": "Signed out on every device"}


@router.post("/auth/2fa/setup")
def twofa_setup(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.totp_enabled:
        raise HTTPException(400, "Two-step sign-in is already on")
    secret = new_totp_secret()
    user.totp_secret = encrypt(secret)
    db.commit()
    return {"secret": secret, "otpauth_uri": otpauth_uri(secret, user.email)}


@router.post("/auth/2fa/enable")
def twofa_enable(body: OtpIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.totp_enabled or not user.totp_secret:
        raise HTTPException(400, "Start set-up first")
    step = verify_totp(decrypt(user.totp_secret), body.code, None)
    if step is None:
        raise HTTPException(400, "That code is not right; check your phone's clock and try again")
    codes = new_recovery_codes()
    user.totp_enabled, user.totp_last_step = True, step
    user.recovery_codes = [sha256(c) for c in codes]
    db.commit()
    return {"recovery_codes": codes, "detail": "Save these recovery codes somewhere safe. Each works once."}


@router.post("/auth/2fa/disable")
def twofa_disable(body: TwoFaDisableIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(400, "Password is wrong")
    user.totp_enabled, user.totp_secret, user.recovery_codes, user.totp_last_step = False, None, None, None
    db.commit()
    return {"detail": "Two-step sign-in is off"}


# ---------------- organizations ----------------
@router.get("/orgs", response_model=list[OrgOut])
def list_orgs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Membership).where(Membership.user_id == user.id)).scalars().all()
    return [OrgOut.model_validate(m.org).model_copy(update={"role": m.role}) for m in rows]


@router.post("/orgs", response_model=OrgOut, status_code=201)
def create_org(body: OrgCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.state_code not in STATES[body.country]:
        raise HTTPException(422, f"Unknown state code {body.state_code} for {body.country}")
    tax_id = body.tax_id.strip().upper() if body.tax_id else None
    if err := validate_tax_id(body.country, tax_id, body.state_code):
        raise HTTPException(422, err)
    info = SUPPORTED_COUNTRIES[body.country]
    org = Organization(name=body.name, country=body.country, base_currency=info["currency"],
                       state_code=body.state_code, tax_id=tax_id, address=body.address,
                       fiscal_year_start_month=info["fy_start"])
    db.add(org)
    db.flush()
    db.add(Membership(user_id=user.id, org_id=org.id, role="owner"))
    for code, name, typ, sub, key in COA[body.country]:
        db.add(Account(org_id=org.id, code=code, name=name, type=typ, subtype=sub, system_key=key))
    for name, kind, rate in DEFAULT_TAX_RATES[body.country]:
        db.add(TaxRate(org_id=org.id, name=name, kind=kind, rate=rate))
    audit(db, org.id, user.id, "create", "organization", org.id)
    db.commit()
    return OrgOut.model_validate(org).model_copy(update={"role": "owner"})


@router.get("/orgs/{org_id}", response_model=OrgOut)
def get_org(ctx: OrgCtx = Depends(viewer)):
    return OrgOut.model_validate(ctx.org).model_copy(update={"role": ctx.role})


@router.patch("/orgs/{org_id}", response_model=OrgOut)
def update_org(body: OrgUpdate, ctx: OrgCtx = Depends(admin)):
    org = ctx.org
    if body.tax_id is not None:
        tid = body.tax_id.strip().upper() or None
        if err := validate_tax_id(org.country, tid, org.state_code):
            raise HTTPException(422, err)
        org.tax_id = tid
    if body.name:
        org.name = body.name
    for field in ("address", "city", "postal_code", "email", "phone"):
        if getattr(body, field) is not None:
            setattr(org, field, getattr(body, field) or None)
    if body.clear_lock_date:
        org.lock_date = None
    elif body.lock_date:
        org.lock_date = body.lock_date
    audit(ctx.db, org.id, ctx.user.id, "update", "organization", org.id,
          body.model_dump(mode="json", exclude_none=True))
    ctx.db.commit()
    return OrgOut.model_validate(org).model_copy(update={"role": ctx.role})


@router.get("/orgs/{org_id}/members", response_model=list[MemberOut])
def list_members(ctx: OrgCtx = Depends(viewer)):
    rows = ctx.db.execute(select(Membership).where(Membership.org_id == ctx.org.id)).scalars().all()
    return [MemberOut(user_id=m.user_id, email=m.user.email, name=m.user.name, role=m.role) for m in rows]


@router.post("/orgs/{org_id}/members", response_model=MemberOut, status_code=201)
def add_member(body: MemberIn, ctx: OrgCtx = Depends(admin)):
    db = ctx.db
    user = db.execute(select(User).where(User.email == body.email.lower())).scalar_one_or_none()
    if not user:
        raise HTTPException(404, "No user with that email; ask them to sign up first")
    existing = db.execute(select(Membership).where(Membership.org_id == ctx.org.id,
                                                   Membership.user_id == user.id)).scalar_one_or_none()
    if existing:
        if existing.role == "owner":
            raise HTTPException(400, "Cannot change the owner's role")
        existing.role = body.role
    else:
        db.add(Membership(org_id=ctx.org.id, user_id=user.id, role=body.role))
    audit(db, ctx.org.id, ctx.user.id, "set_role", "member", user.id, {"role": body.role})
    db.commit()
    return MemberOut(user_id=user.id, email=user.email, name=user.name, role=body.role)


@router.get("/orgs/{org_id}/audit-log")
def audit_log(limit: int = Query(100, ge=1, le=1000), ctx: OrgCtx = Depends(admin)):
    rows = ctx.db.execute(select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.user_id)
                          .where(AuditLog.org_id == ctx.org.id)
                          .order_by(AuditLog.id.desc()).limit(limit)).all()
    return [{"id": a.id, "at": a.at, "user": email, "action": a.action, "entity": a.entity,
             "entity_id": a.entity_id, "detail": a.detail} for a, email in rows]


# ---------------- accounts ----------------
@router.get("/orgs/{org_id}/accounts", response_model=list[AccountOut])
def list_accounts(ctx: OrgCtx = Depends(viewer)):
    db = ctx.db
    sums = dict(
        (aid, (int(dr), int(cr))) for aid, dr, cr in db.execute(
            select(JournalLine.account_id, func.sum(JournalLine.debit), func.sum(JournalLine.credit))
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(JournalEntry.org_id == ctx.org.id).group_by(JournalLine.account_id)
        ).all()
    )
    out = []
    for a in db.execute(select(Account).where(Account.org_id == ctx.org.id).order_by(Account.code)).scalars():
        dr, cr = sums.get(a.id, (0, 0))
        bal = dr - cr if a.type in ("asset", "expense") else cr - dr
        out.append(AccountOut.model_validate(a).model_copy(update={"balance": from_minor(bal)}))
    return out


@router.post("/orgs/{org_id}/accounts", response_model=AccountOut, status_code=201)
def create_account(body: AccountIn, ctx: OrgCtx = Depends(accountant)):
    db = ctx.db
    if db.execute(select(Account).where(Account.org_id == ctx.org.id, Account.code == body.code)).scalar_one_or_none():
        raise HTTPException(409, f"Account code {body.code} already exists")
    if body.subtype == "bank" and body.type != "asset":
        raise HTTPException(422, "Bank accounts must be assets")
    acct = Account(org_id=ctx.org.id, **body.model_dump())
    db.add(acct)
    db.flush()
    audit(db, ctx.org.id, ctx.user.id, "create", "account", acct.id, {"code": acct.code})
    db.commit()
    return acct


@router.patch("/orgs/{org_id}/accounts/{account_id}", response_model=AccountOut)
def update_account(account_id: int, body: AccountUpdate, ctx: OrgCtx = Depends(accountant)):
    acct = ctx.db.get(Account, account_id)
    if not acct or acct.org_id != ctx.org.id:
        raise HTTPException(404, "Account not found")
    if body.is_active is False and acct.system_key:
        raise HTTPException(400, "System accounts cannot be deactivated")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(acct, k, v)
    audit(ctx.db, ctx.org.id, ctx.user.id, "update", "account", acct.id, body.model_dump(exclude_none=True))
    ctx.db.commit()
    return acct


# ---------------- tax rates ----------------
@router.get("/orgs/{org_id}/tax-rates", response_model=list[TaxRateOut])
def list_tax_rates(ctx: OrgCtx = Depends(viewer)):
    return ctx.db.execute(select(TaxRate).where(TaxRate.org_id == ctx.org.id).order_by(TaxRate.rate)).scalars().all()


@router.post("/orgs/{org_id}/tax-rates", response_model=TaxRateOut, status_code=201)
def create_tax_rate(body: TaxRateIn, ctx: OrgCtx = Depends(accountant)):
    tr = TaxRate(org_id=ctx.org.id, name=body.name, kind=TAX_KIND_FOR_COUNTRY[ctx.org.country], rate=body.rate)
    ctx.db.add(tr)
    ctx.db.flush()
    audit(ctx.db, ctx.org.id, ctx.user.id, "create", "tax_rate", tr.id, {"rate": str(body.rate)})
    ctx.db.commit()
    return tr


@router.patch("/orgs/{org_id}/tax-rates/{tax_id}", response_model=TaxRateOut)
def update_tax_rate(tax_id: int, body: TaxRateIn, ctx: OrgCtx = Depends(accountant)):
    """Changing a rate only affects documents created afterwards; posted documents keep their tax."""
    tr = ctx.db.get(TaxRate, tax_id)
    if not tr or tr.org_id != ctx.org.id:
        raise HTTPException(404, "Tax rate not found")
    tr.name, tr.rate = body.name, body.rate
    audit(ctx.db, ctx.org.id, ctx.user.id, "update", "tax_rate", tr.id, {"rate": str(body.rate)})
    ctx.db.commit()
    return tr


# ---------------- contacts ----------------
def _validate_contact(body: ContactIn, org: Organization) -> dict:
    data = body.model_dump()
    data["currency"] = data["currency"] or (org.base_currency if body.country == org.country else
                                            SUPPORTED_COUNTRIES.get(body.country, {}).get("currency", "USD"))
    if body.country in STATES and body.state_code and body.state_code not in STATES[body.country]:
        raise HTTPException(422, f"Unknown state code {body.state_code}")
    if data["tax_id"]:
        data["tax_id"] = data["tax_id"].strip().upper()
        if body.country in ("US", "IN"):
            if err := validate_tax_id(body.country, data["tax_id"], body.state_code):
                raise HTTPException(422, err)
    return data


@router.get("/orgs/{org_id}/contacts", response_model=list[ContactOut])
def list_contacts(kind: str | None = None, ctx: OrgCtx = Depends(viewer)):
    stmt = select(Contact).where(Contact.org_id == ctx.org.id).order_by(Contact.name)
    if kind in ("customer", "vendor"):
        stmt = stmt.where(Contact.kind.in_((kind, "both")))
    return ctx.db.execute(stmt).scalars().all()


@router.post("/orgs/{org_id}/contacts", response_model=ContactOut, status_code=201)
def create_contact(body: ContactIn, ctx: OrgCtx = Depends(accountant)):
    c = Contact(org_id=ctx.org.id, **_validate_contact(body, ctx.org))
    ctx.db.add(c)
    ctx.db.flush()
    audit(ctx.db, ctx.org.id, ctx.user.id, "create", "contact", c.id, {"name": c.name})
    ctx.db.commit()
    return c


@router.get("/orgs/{org_id}/contacts/{contact_id}", response_model=ContactOut)
def get_contact(contact_id: int, ctx: OrgCtx = Depends(viewer)):
    c = ctx.db.get(Contact, contact_id)
    if not c or c.org_id != ctx.org.id:
        raise HTTPException(404, "Contact not found")
    return c


@router.put("/orgs/{org_id}/contacts/{contact_id}", response_model=ContactOut)
def update_contact(contact_id: int, body: ContactIn, ctx: OrgCtx = Depends(accountant)):
    c = ctx.db.get(Contact, contact_id)
    if not c or c.org_id != ctx.org.id:
        raise HTTPException(404, "Contact not found")
    for k, v in _validate_contact(body, ctx.org).items():
        setattr(c, k, v)
    audit(ctx.db, ctx.org.id, ctx.user.id, "update", "contact", c.id)
    ctx.db.commit()
    return c
