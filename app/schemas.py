from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .money import from_minor

Money = Decimal


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- auth ----
class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(ORM):
    id: int
    email: str
    name: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---- organizations ----
class OrgCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    country: Literal["US", "IN"]
    state_code: str
    tax_id: str | None = None
    address: str | None = None


class OrgUpdate(BaseModel):
    name: str | None = None
    tax_id: str | None = None
    address: str | None = None
    lock_date: date | None = None
    clear_lock_date: bool = False


class OrgOut(ORM):
    id: int
    name: str
    country: str
    base_currency: str
    state_code: str | None
    tax_id: str | None
    address: str | None
    fiscal_year_start_month: int
    lock_date: date | None
    role: str | None = None


class MemberIn(BaseModel):
    email: EmailStr
    role: Literal["admin", "accountant", "viewer"]


class MemberOut(BaseModel):
    user_id: int
    email: str
    name: str
    role: str


# ---- accounts / tax ----
AccountType = Literal["asset", "liability", "equity", "income", "expense"]


class AccountIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=200)
    type: AccountType
    subtype: str | None = None
    description: str | None = None


class AccountUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None


class AccountOut(ORM):
    id: int
    code: str
    name: str
    type: str
    subtype: str | None
    system_key: str | None
    description: str | None
    is_active: bool
    balance: Money | None = None


class TaxRateIn(BaseModel):
    name: str
    rate: Decimal = Field(ge=0, le=100)


class TaxRateOut(ORM):
    id: int
    name: str
    kind: str
    rate: Decimal
    is_active: bool


# ---- contacts ----
class ContactIn(BaseModel):
    kind: Literal["customer", "vendor", "both"]
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None
    phone: str | None = None
    country: str = Field(min_length=2, max_length=2)
    state_code: str | None = None
    tax_id: str | None = None
    address: str | None = None
    currency: str | None = None

    @field_validator("country", "currency")
    @classmethod
    def upper(cls, v):
        return v.upper() if v else v

    @field_validator("email", mode="before")
    @classmethod
    def blank_email(cls, v):
        return v or None


class ContactOut(ORM):
    id: int
    kind: str
    name: str
    email: str | None
    phone: str | None
    country: str
    state_code: str | None
    tax_id: str | None
    address: str | None
    currency: str


# ---- journals ----
class JournalLineIn(BaseModel):
    account_id: int
    debit: Money = Decimal(0)
    credit: Money = Decimal(0)
    description: str | None = None
    contact_id: int | None = None


class JournalIn(BaseModel):
    date: date
    memo: str | None = None
    lines: list[JournalLineIn] = Field(min_length=2)


class JournalLineOut(BaseModel):
    account_id: int
    account_code: str
    account_name: str
    debit: Money
    credit: Money
    description: str | None
    contact_id: int | None


class JournalOut(BaseModel):
    id: int
    number: str
    date: date
    memo: str | None
    source_type: str
    source_id: int | None
    currency: str
    exchange_rate: Decimal
    reverses_id: int | None
    reversed_by_id: int | None
    created_at: datetime
    lines: list[JournalLineOut]


def journal_out(je) -> JournalOut:
    return JournalOut(
        id=je.id, number=je.number, date=je.date, memo=je.memo, source_type=je.source_type,
        source_id=je.source_id, currency=je.currency, exchange_rate=je.exchange_rate,
        reverses_id=je.reverses_id, reversed_by_id=je.reversed_by_id, created_at=je.created_at,
        lines=[JournalLineOut(account_id=ln.account_id, account_code=ln.account.code,
                              account_name=ln.account.name, debit=from_minor(ln.debit),
                              credit=from_minor(ln.credit), description=ln.description,
                              contact_id=ln.contact_id) for ln in je.lines],
    )


# ---- invoices / bills ----
class DocLineIn(BaseModel):
    description: str = Field(min_length=1)
    quantity: Decimal = Decimal(1)
    unit_price: Decimal
    account_id: int | None = None
    tax_rate_id: int | None = None
    hsn_sac: str | None = None


class DocIn(BaseModel):
    contact_id: int
    issue_date: date
    due_date: date | None = None
    currency: str | None = None
    exchange_rate: Decimal | None = None
    place_of_supply: str | None = None
    reference: str | None = None
    notes: str | None = None
    lines: list[DocLineIn] = Field(min_length=1)


class DocUpdate(BaseModel):
    contact_id: int | None = None
    issue_date: date | None = None
    due_date: date | None = None
    exchange_rate: Decimal | None = None
    place_of_supply: str | None = None
    reference: str | None = None
    notes: str | None = None
    lines: list[DocLineIn] | None = None


class DocLineOut(BaseModel):
    position: int
    description: str
    hsn_sac: str | None
    quantity: Decimal
    unit_price: Decimal
    account_id: int
    tax_rate_id: int | None
    amount: Money
    tax_amount: Money
    tax_detail: dict[str, Money]


class PaymentIn(BaseModel):
    date: date
    amount: Decimal = Field(gt=0)
    bank_account_id: int | None = None
    exchange_rate: Decimal | None = None
    method: str | None = None
    reference: str | None = None


class PaymentOut(BaseModel):
    id: int
    number: str
    document_id: int
    document_number: str
    date: date
    amount: Money
    currency: str
    exchange_rate: Decimal
    bank_account_id: int
    method: str | None
    reference: str | None
    status: str
    journal_entry_id: int | None


def payment_out(p) -> PaymentOut:
    return PaymentOut(id=p.id, number=p.number, document_id=p.document_id,
                      document_number=p.document.number, date=p.date, amount=from_minor(p.amount),
                      currency=p.document.currency, exchange_rate=p.exchange_rate,
                      bank_account_id=p.bank_account_id, method=p.method, reference=p.reference,
                      status=p.status, journal_entry_id=p.journal_entry_id)


class DocOut(BaseModel):
    id: int
    doc_type: str
    number: str
    reference: str | None
    contact: ContactOut
    issue_date: date
    due_date: date
    currency: str
    exchange_rate: Decimal
    place_of_supply: str | None
    status: str
    overdue: bool
    subtotal: Money
    tax_total: Money
    total: Money
    total_base: Money
    amount_paid: Money
    amount_due: Money
    journal_entry_id: int | None
    notes: str | None
    lines: list[DocLineOut]
    payments: list[PaymentOut] = []


def doc_out(d, today: date, payments=()) -> DocOut:
    return DocOut(
        id=d.id, doc_type=d.doc_type, number=d.number, reference=d.reference,
        contact=ContactOut.model_validate(d.contact), issue_date=d.issue_date, due_date=d.due_date,
        currency=d.currency, exchange_rate=d.exchange_rate, place_of_supply=d.place_of_supply,
        status=d.status, overdue=d.status in ("open", "partial") and d.due_date < today,
        subtotal=from_minor(d.subtotal), tax_total=from_minor(d.tax_total), total=from_minor(d.total),
        total_base=from_minor(d.total_base), amount_paid=from_minor(d.amount_paid),
        amount_due=from_minor(d.total - d.amount_paid if d.status != "void" else 0),
        journal_entry_id=d.journal_entry_id, notes=d.notes,
        lines=[DocLineOut(position=ln.position, description=ln.description, hsn_sac=ln.hsn_sac,
                          quantity=ln.quantity, unit_price=ln.unit_price, account_id=ln.account_id,
                          tax_rate_id=ln.tax_rate_id, amount=from_minor(ln.amount),
                          tax_amount=from_minor(ln.tax_amount),
                          tax_detail={k: from_minor(v) for k, v in (ln.tax_detail or {}).items()})
               for ln in d.lines],
        payments=[payment_out(p) for p in payments],
    )
