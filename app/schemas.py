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
    otp: str | None = None  # authenticator code or recovery code when two-step sign-in is on


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class OtpIn(BaseModel):
    code: str


class TwoFaDisableIn(BaseModel):
    password: str


class UserOut(ORM):
    id: int
    email: str
    name: str
    totp_enabled: bool = False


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
    city: str | None = None
    postal_code: str | None = None
    email: EmailStr | None = None
    phone: str | None = None

    @field_validator("email", mode="before")
    @classmethod
    def blank_email(cls, v):
        return v or None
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
    city: str | None = None
    postal_code: str | None = None
    email: str | None = None
    phone: str | None = None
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
    name: str = Field(min_length=1, max_length=100)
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
    city: str | None = None
    postal_code: str | None = None
    currency: str | None = None
    is_1099: bool = False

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
    city: str | None = None
    postal_code: str | None = None
    currency: str
    is_1099: bool = False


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
    """Fields left out are filled from the item (price, account, tax, HSN/SAC, unit)."""
    description: str | None = None
    item_id: int | None = None
    quantity: Decimal = Decimal(1)
    unit_price: Decimal | None = None
    account_id: int | None = None
    tax_rate_id: int | None = None
    hsn_sac: str | None = None
    unit: str | None = None


class TransportIn(BaseModel):
    """E-way bill Part A/B details (India). None of these affect the ledger."""
    mode: Literal["road", "rail", "air", "ship"] = "road"
    distance_km: int | None = Field(None, ge=0, le=4000)
    vehicle_no: str | None = Field(None, max_length=20)
    vehicle_type: Literal["regular", "odc"] = "regular"
    transporter_id: str | None = Field(None, max_length=15)
    transporter_name: str | None = Field(None, max_length=100)
    doc_no: str | None = Field(None, max_length=30)     # LR / RR / AWB / bill of lading number
    doc_date: date | None = None
    ewb_no: str | None = Field(None, max_length=12)     # e-way bill number, once generated on the portal
    ewb_date: date | None = None


class DocIn(BaseModel):
    contact_id: int
    issue_date: date
    due_date: date | None = None
    currency: str | None = None
    exchange_rate: Decimal | None = None
    place_of_supply: str | None = None
    reference: str | None = None
    notes: str | None = None
    original_id: int | None = None   # credit/debit notes: the invoice/bill being adjusted
    round_off: bool = False          # round the total to a whole currency unit
    tds_rate: Decimal | None = Field(None, ge=0, le=100)  # bills, India
    tds_section: str | None = None
    reverse_charge: bool = False     # India: GST payable by the recipient
    tcs_rate: Decimal | None = Field(None, ge=0, le=100)  # India: income-tax TCS (s.206C)
    tcs_section: str | None = None
    transport: TransportIn | None = None
    lines: list[DocLineIn] = Field(min_length=1)


class DocUpdate(BaseModel):
    contact_id: int | None = None
    issue_date: date | None = None
    due_date: date | None = None
    exchange_rate: Decimal | None = None
    place_of_supply: str | None = None
    reference: str | None = None
    notes: str | None = None
    round_off: bool | None = None
    tds_rate: Decimal | None = Field(None, ge=0, le=100)
    tds_section: str | None = None
    reverse_charge: bool | None = None
    tcs_rate: Decimal | None = Field(None, ge=0, le=100)
    tcs_section: str | None = None
    transport: TransportIn | None = None
    lines: list[DocLineIn] | None = None


class DocLineOut(BaseModel):
    position: int
    description: str
    hsn_sac: str | None
    quantity: Decimal
    unit_price: Decimal
    account_id: int
    tax_rate_id: int | None
    item_id: int | None = None
    unit: str | None = None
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
    tds_amount: Decimal = Field(Decimal(0), ge=0)  # India: TDS deducted by the customer
    tcs_amount: Decimal = Field(Decimal(0), ge=0)  # India: GST TCS deducted by an e-commerce operator


class PaymentOut(BaseModel):
    id: int
    number: str
    document_id: int
    document_number: str
    date: date
    amount: Money
    tds_amount: Money = Decimal(0)
    tcs_amount: Money = Decimal(0)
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
                      tds_amount=from_minor(p.tds_amount), tcs_amount=from_minor(p.tcs_amount or 0),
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
    round_off: Money = Decimal(0)
    total: Money
    tds_section: str | None = None
    tds_rate: Decimal | None = None
    tds_amount: Money = Decimal(0)
    reverse_charge: bool = False
    tcs_section: str | None = None
    tcs_rate: Decimal | None = None
    tcs_amount: Money = Decimal(0)
    transport: dict | None = None
    share_token: str | None = None
    total_base: Money
    amount_paid: Money
    amount_credited: Money = Decimal(0)
    amount_due: Money
    original_id: int | None = None
    original_number: str | None = None
    converted_to_id: int | None = None
    recurring_id: int | None = None
    emailed_at: datetime | None = None
    journal_entry_id: int | None
    notes: str | None
    lines: list[DocLineOut]
    payments: list[PaymentOut] = []


def doc_out(d, today: date, payments=(), original_number: str | None = None) -> DocOut:
    return DocOut(
        id=d.id, doc_type=d.doc_type, number=d.number, reference=d.reference,
        contact=ContactOut.model_validate(d.contact), issue_date=d.issue_date, due_date=d.due_date,
        currency=d.currency, exchange_rate=d.exchange_rate, place_of_supply=d.place_of_supply,
        status=d.status, overdue=d.doc_type in ("invoice", "bill") and d.status in ("open", "partial") and d.due_date < today,
        subtotal=from_minor(d.subtotal), tax_total=from_minor(d.tax_total), round_off=from_minor(d.round_off),
        total=from_minor(d.total), tds_section=d.tds_section, tds_rate=d.tds_rate, tds_amount=from_minor(d.tds_amount),
        reverse_charge=bool(d.reverse_charge), tcs_section=d.tcs_section, tcs_rate=d.tcs_rate,
        tcs_amount=from_minor(d.tcs_amount or 0), transport=d.transport, share_token=d.share_token,
        total_base=from_minor(d.total_base), amount_paid=from_minor(d.amount_paid),
        amount_credited=from_minor(d.amount_credited),
        amount_due=from_minor(d.outstanding if d.status not in ("void", "converted", "declined") else 0),
        original_id=d.original_id, original_number=original_number, converted_to_id=d.converted_to_id,
        recurring_id=d.recurring_id, emailed_at=d.emailed_at,
        journal_entry_id=d.journal_entry_id, notes=d.notes,
        lines=[DocLineOut(position=ln.position, description=ln.description, hsn_sac=ln.hsn_sac,
                          quantity=ln.quantity, unit_price=ln.unit_price, account_id=ln.account_id,
                          tax_rate_id=ln.tax_rate_id, item_id=ln.item_id, unit=ln.unit, amount=from_minor(ln.amount),
                          tax_amount=from_minor(ln.tax_amount),
                          tax_detail={k: from_minor(v) for k, v in (ln.tax_detail or {}).items()})
               for ln in d.lines],
        payments=[payment_out(p) for p in payments],
    )


class CreditApplyIn(BaseModel):
    target_id: int
    amount: Decimal = Field(gt=0)


class EmailIn(BaseModel):
    to: EmailStr | None = None
    subject: str | None = None
    message: str | None = None


class QuoteStatusIn(BaseModel):
    status: Literal["draft", "sent", "accepted", "declined"]


# ---- items ----
class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["service", "inventory", "non_inventory"] = "service"
    sku: str | None = None
    description: str | None = None
    unit: str | None = None
    hsn_sac: str | None = None
    sale_price: Decimal | None = Field(None, ge=0)
    purchase_price: Decimal | None = Field(None, ge=0)
    income_account_id: int | None = None
    expense_account_id: int | None = None
    tax_rate_id: int | None = None
    reorder_level: Decimal | None = Field(None, ge=0)
    is_active: bool = True


class ItemOut(ORM):
    id: int
    name: str
    kind: str
    sku: str | None
    description: str | None
    unit: str | None
    hsn_sac: str | None
    sale_price: Decimal | None
    purchase_price: Decimal | None
    income_account_id: int | None
    expense_account_id: int | None
    tax_rate_id: int | None
    reorder_level: Decimal | None
    is_active: bool
    qty_on_hand: Decimal
    stock_value: Money = Decimal(0)

    @field_validator("stock_value", mode="before")
    @classmethod
    def minor(cls, v):
        return from_minor(v) if isinstance(v, int) else v


class StockAdjustIn(BaseModel):
    date: date
    qty_change: Decimal
    unit_cost: Decimal | None = Field(None, ge=0)
    account_id: int | None = None
    reason: str | None = None


# ---- recurring ----
class RecurringIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    contact_id: int
    frequency: Literal["week", "month", "quarter", "year"]
    interval: int = Field(1, ge=1, le=36)
    start_date: date
    end_date: date | None = None
    due_days: int = Field(30, ge=0, le=365)
    auto_approve: bool = False
    auto_email: bool = False
    active: bool = True
    currency: str | None = None
    exchange_rate: Decimal | None = None
    place_of_supply: str | None = None
    notes: str | None = None
    round_off: bool = False
    lines: list[DocLineIn] = Field(min_length=1)


class RecurringOut(BaseModel):
    id: int
    name: str
    contact: ContactOut
    frequency: str
    interval: int
    start_date: date
    end_date: date | None
    next_date: date
    occurrences: int
    due_days: int
    auto_approve: bool
    auto_email: bool
    active: bool
    template: dict
    last_document_id: int | None
    last_error: str | None


# ---- banking ----
class BankImportIn(BaseModel):
    account_id: int
    format: Literal["csv", "ofx"] = "csv"
    content: str = Field(min_length=1, max_length=5_000_000)


class BankLineOut(ORM):
    id: int
    bank_account_id: int
    date: date
    description: str
    reference: str | None
    amount: Money
    status: str
    journal_line_id: int | None

    @field_validator("amount", mode="before")
    @classmethod
    def minor(cls, v):
        return from_minor(v) if isinstance(v, int) else v


class BankMatchIn(BaseModel):
    journal_line_id: int


class BankCreateIn(BaseModel):
    account_id: int
    contact_id: int | None = None
    description: str | None = None


class BankPayIn(BaseModel):
    document_id: int


class BankRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    match_text: str = Field(min_length=1, max_length=200)
    direction: Literal["any", "in", "out"] = "any"
    account_id: int
    contact_id: int | None = None
    priority: int = 100


class BankRuleOut(ORM):
    id: int
    name: str
    match_text: str
    direction: str
    account_id: int
    contact_id: int | None
    priority: int


class GatewayIn(BaseModel):
    secret_key: str = Field(min_length=8, max_length=300)
    webhook_secret: str = Field(min_length=8, max_length=300)
    key_id: str | None = None           # Razorpay only
    deposit_account_id: int | None = None


# ---- vouchers (payment / receipt / contra) ----
class VoucherLineIn(BaseModel):
    account_id: int
    amount: Money = Field(gt=0, max_digits=15, decimal_places=2)
    description: str | None = Field(None, max_length=500)


class VoucherIn(BaseModel):
    kind: Literal["payment", "receipt", "contra"]
    date: date
    cash_account_id: int
    contact_id: int | None = None
    method: str | None = Field(None, max_length=30)
    reference: str | None = Field(None, max_length=100)
    narration: str | None = Field(None, max_length=2000)
    lines: list[VoucherLineIn] = Field(min_length=1, max_length=50)


class VoucherLineOut(BaseModel):
    account_id: int
    account_code: str
    account_name: str
    amount: Money
    description: str | None


class VoucherOut(BaseModel):
    id: int
    kind: str
    number: str
    date: date
    contact_id: int | None
    contact_name: str | None
    cash_account_id: int
    cash_account_name: str
    amount: Money
    method: str | None
    reference: str | None
    narration: str | None
    status: str
    journal_entry_id: int | None
    created_at: datetime
    lines: list[VoucherLineOut]


def voucher_out(v) -> VoucherOut:
    return VoucherOut(
        id=v.id, kind=v.kind, number=v.number, date=v.date, contact_id=v.contact_id,
        contact_name=v.contact.name if v.contact else None, cash_account_id=v.cash_account_id,
        cash_account_name=v.cash_account.name, amount=from_minor(v.amount), method=v.method,
        reference=v.reference, narration=v.narration, status=v.status, journal_entry_id=v.journal_entry_id,
        created_at=v.created_at,
        lines=[VoucherLineOut(account_id=ln.account_id, account_code=ln.account.code, account_name=ln.account.name,
                              amount=from_minor(ln.amount), description=ln.description) for ln in v.lines])
