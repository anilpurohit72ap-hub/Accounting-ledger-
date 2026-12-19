from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON, BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint,
)
from sqlalchemy.sql.expression import false as sa_false
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DecimalText(TypeDecorator):
    """Exact decimal stored as text (portable across SQLite and PostgreSQL)."""
    impl = String(40)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else str(Decimal(str(value)))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(200))
    token_version: Mapped[int] = mapped_column(Integer, default=0)  # bump to sign out every session
    totp_secret: Mapped[str | None] = mapped_column(String(300))     # encrypted
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)   # blocks code replay
    recovery_codes: Mapped[list | None] = mapped_column(JSON)       # sha256 hashes, single use
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(2))           # US | IN
    base_currency: Mapped[str] = mapped_column(String(3))     # USD | INR
    state_code: Mapped[str | None] = mapped_column(String(4))  # US state / India GST state code
    tax_id: Mapped[str | None] = mapped_column(String(30))     # EIN / GSTIN
    address: Mapped[str | None] = mapped_column(Text)
    fiscal_year_start_month: Mapped[int] = mapped_column(Integer, default=1)
    lock_date: Mapped[date | None] = mapped_column(Date)       # no postings on/before this date
    seq_invoice: Mapped[int] = mapped_column(Integer, default=1)
    seq_bill: Mapped[int] = mapped_column(Integer, default=1)
    seq_journal: Mapped[int] = mapped_column(Integer, default=1)
    seq_payment: Mapped[int] = mapped_column(Integer, default=1)
    seq_credit_note: Mapped[int] = mapped_column(Integer, default=1)
    seq_debit_note: Mapped[int] = mapped_column(Integer, default=1)
    seq_quote: Mapped[int] = mapped_column(Integer, default=1)
    # payment, receipt and contra vouchers (PV-, RV-, CV-)
    seq_pv: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    seq_rv: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    seq_cv: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    city: Mapped[str | None] = mapped_column(String(100))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "org_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20))  # owner | admin | accountant | viewer
    user: Mapped[User] = relationship()
    org: Mapped[Organization] = relationship()


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("org_id", "code"),
        UniqueConstraint("org_id", "system_key"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(10))  # asset | liability | equity | income | expense
    subtype: Mapped[str | None] = mapped_column(String(30))  # bank | cogs | tax | ...
    system_key: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Contact(Base):
    __tablename__ = "contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # customer | vendor | both
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(50))
    country: Mapped[str] = mapped_column(String(2))
    state_code: Mapped[str | None] = mapped_column(String(4))
    tax_id: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(String(3))
    city: Mapped[str | None] = mapped_column(String(100))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    is_1099: Mapped[bool] = mapped_column(Boolean, default=False)  # US: vendor gets a 1099-NEC
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TaxRate(Base):
    __tablename__ = "tax_rates"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20))  # gst | sales_tax
    rate: Mapped[Decimal] = mapped_column(DecimalText)  # percent, e.g. 18 or 8.875
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    __table_args__ = (UniqueConstraint("org_id", "number"), Index("ix_je_org_date", "org_id", "date"))
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    number: Mapped[str] = mapped_column(String(30))
    date: Mapped[date] = mapped_column(Date)
    memo: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(20), default="manual")  # manual|invoice|bill|payment|reversal
    source_id: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    exchange_rate: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(1))
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"))
    reversed_by_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    lines: Mapped[list["JournalLine"]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", order_by="JournalLine.id"
    )


class JournalLine(Base):
    __tablename__ = "journal_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    description: Mapped[str | None] = mapped_column(Text)
    debit: Mapped[int] = mapped_column(BigInteger, default=0)   # base currency, minor units
    credit: Mapped[int] = mapped_column(BigInteger, default=0)  # base currency, minor units
    fc_amount: Mapped[int | None] = mapped_column(BigInteger)   # transaction currency, signed (+debit)
    entry: Mapped[JournalEntry] = relationship(back_populates="lines")
    account: Mapped[Account] = relationship()


class Document(Base):
    """Sales invoice or purchase bill."""
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("org_id", "doc_type", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[str] = mapped_column(String(20))  # invoice | bill | credit_note | debit_note | quote
    number: Mapped[str] = mapped_column(String(30))
    reference: Mapped[str | None] = mapped_column(String(100))  # PO / vendor bill number
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    issue_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    exchange_rate: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(1))
    place_of_supply: Mapped[str | None] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(10), default="draft")  # draft|open|partial|paid|void
    subtotal: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_total: Mapped[int] = mapped_column(BigInteger, default=0)
    total: Mapped[int] = mapped_column(BigInteger, default=0)
    total_base: Mapped[int] = mapped_column(BigInteger, default=0)
    amount_paid: Mapped[int] = mapped_column(BigInteger, default=0)
    amount_paid_base: Mapped[int] = mapped_column(BigInteger, default=0)
    journal_entry_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"))
    notes: Mapped[str | None] = mapped_column(Text)
    # credit/debit notes point at the invoice/bill they adjust; quotes point at the invoice made from them
    original_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    converted_to_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    recurring_id: Mapped[int | None] = mapped_column(Integer)
    amount_credited: Mapped[int] = mapped_column(BigInteger, default=0)  # part of amount_paid settled by credits
    round_off: Mapped[int] = mapped_column(BigInteger, default=0)       # included in total
    tds_section: Mapped[str | None] = mapped_column(String(20))
    tds_rate: Mapped[Decimal | None] = mapped_column(DecimalText)
    tds_amount: Mapped[int] = mapped_column(BigInteger, default=0)      # withheld from vendor (bills)
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # India: GST payable by the recipient (reverse charge). The tax is shown and reported, but it is
    # not part of the total charged by the supplier.
    reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    # India: income-tax TCS (s.206C) added to the invoice/bill and included in the total
    tcs_section: Mapped[str | None] = mapped_column(String(20))
    tcs_rate: Mapped[Decimal | None] = mapped_column(DecimalText)
    tcs_amount: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    # India: transport details for the e-way bill, and the e-way bill number once generated
    transport: Mapped[dict | None] = mapped_column(JSON)
    # Unguessable token for the customer's view-only link (/i/<token>), e.g. shared on WhatsApp. None = not shared
    share_token: Mapped[str | None] = mapped_column(String(48), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    contact: Mapped[Contact] = relationship()

    @property
    def due_total(self) -> int:
        """What the contact settles in cash/credits: total less TDS withheld."""
        return self.total - (self.tds_amount or 0)

    @property
    def outstanding(self) -> int:
        return self.due_total - self.amount_paid
    lines: Mapped[list["DocumentLine"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="DocumentLine.position"
    )


class DocumentLine(Base):
    __tablename__ = "document_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    hsn_sac: Mapped[str | None] = mapped_column(String(10))
    quantity: Mapped[Decimal] = mapped_column(DecimalText)
    unit_price: Mapped[Decimal] = mapped_column(DecimalText)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    tax_rate_id: Mapped[int | None] = mapped_column(ForeignKey("tax_rates.id"))
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))
    unit: Mapped[str | None] = mapped_column(String(20))
    amount: Mapped[int] = mapped_column(BigInteger)       # net, minor units, doc currency
    tax_amount: Mapped[int] = mapped_column(BigInteger)
    tax_detail: Mapped[dict] = mapped_column(JSON, default=dict)  # {"output_cgst": 900, ...}
    document: Mapped[Document] = relationship(back_populates="lines")


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("org_id", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    number: Mapped[str] = mapped_column(String(30))
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    date: Mapped[date] = mapped_column(Date)
    amount: Mapped[int] = mapped_column(BigInteger)          # document currency
    exchange_rate: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(1))
    applied_base: Mapped[int] = mapped_column(BigInteger)    # AR/AP relieved, base currency
    bank_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    method: Mapped[str | None] = mapped_column(String(30))
    reference: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void
    tds_amount: Mapped[int] = mapped_column(BigInteger, default=0)  # TDS the customer deducted (India)
    # GST TCS (CGST Act s.52) deducted by an e-commerce operator from the payout (India)
    tcs_amount: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    journal_entry_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    document: Mapped[Document] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(50))
    entity: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[dict | None] = mapped_column(JSON)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Item(Base):
    """Product or service. Inventory items track quantity and value (weighted-average cost)."""
    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("org_id", "sku"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    sku: Mapped[str | None] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(15))  # service | inventory | non_inventory
    description: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(String(20))  # e.g. NOS, KGS, HRS
    hsn_sac: Mapped[str | None] = mapped_column(String(10))
    sale_price: Mapped[Decimal | None] = mapped_column(DecimalText)
    purchase_price: Mapped[Decimal | None] = mapped_column(DecimalText)
    income_account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    expense_account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    tax_rate_id: Mapped[int | None] = mapped_column(ForeignKey("tax_rates.id"))
    qty_on_hand: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    stock_value: Mapped[int] = mapped_column(BigInteger, default=0)  # base currency minor units
    reorder_level: Mapped[Decimal | None] = mapped_column(DecimalText)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    @property
    def tracked(self) -> bool:
        return self.kind == "inventory"


class InventoryMovement(Base):
    __tablename__ = "inventory_movements"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    date: Mapped[date] = mapped_column(Date)
    qty: Mapped[Decimal] = mapped_column(DecimalText)   # + in, - out
    value: Mapped[int] = mapped_column(BigInteger)      # base currency, signed
    source_type: Mapped[str] = mapped_column(String(20))  # invoice|bill|credit_note|debit_note|adjustment|void
    source_id: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    journal_entry_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CreditAllocation(Base):
    """Part of a credit note (or vendor debit note) applied against an invoice (or bill)."""
    __tablename__ = "credit_allocations"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    credit_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    date: Mapped[date] = mapped_column(Date)
    amount: Mapped[int] = mapped_column(BigInteger)        # document currency
    credit_base: Mapped[int] = mapped_column(BigInteger)   # base relieved on the credit note
    target_base: Mapped[int] = mapped_column(BigInteger)   # base relieved on the invoice/bill
    fx_journal_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"))
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void


class RecurringInvoice(Base):
    __tablename__ = "recurring_invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    name: Mapped[str] = mapped_column(String(200))
    frequency: Mapped[str] = mapped_column(String(10))   # week | month | quarter | year
    interval: Mapped[int] = mapped_column(Integer, default=1)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    next_date: Mapped[date] = mapped_column(Date, index=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=0)
    due_days: Mapped[int] = mapped_column(Integer, default=30)
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_email: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    template: Mapped[dict] = mapped_column(JSON)  # lines, notes, currency, exchange_rate, place_of_supply, round_off
    last_document_id: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    contact: Mapped[Contact] = relationship()


class BankStatementLine(Base):
    __tablename__ = "bank_statement_lines"
    __table_args__ = (UniqueConstraint("org_id", "bank_account_id", "fingerprint"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    bank_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    date: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(String(100))
    amount: Mapped[int] = mapped_column(BigInteger)  # + money in, - money out (base currency)
    fingerprint: Mapped[str] = mapped_column(String(64))
    import_batch: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="unmatched")  # unmatched | matched | excluded
    journal_line_id: Mapped[int | None] = mapped_column(ForeignKey("journal_lines.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BankRule(Base):
    """'If the description contains X, post it to account Y' for recurring bank items."""
    __tablename__ = "bank_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    match_text: Mapped[str] = mapped_column(String(200))
    direction: Mapped[str] = mapped_column(String(5), default="any")  # any | in | out
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    priority: Mapped[int] = mapped_column(Integer, default=100)


class LoginFailure(Base):
    __tablename__ = "login_failures"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    ip: Mapped[str | None] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class PasswordReset(Base):
    __tablename__ = "password_resets"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaymentGateway(Base):
    """A business's own Stripe or Razorpay account (secrets encrypted at rest)."""
    __tablename__ = "payment_gateways"
    __table_args__ = (UniqueConstraint("org_id", "provider"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(20))  # stripe | razorpay
    key_id: Mapped[str | None] = mapped_column(String(100))  # Razorpay key id (public)
    secret_enc: Mapped[str] = mapped_column(Text)
    webhook_secret_enc: Mapped[str] = mapped_column(Text)
    deposit_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))  # where payouts are tracked
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class PaymentLink(Base):
    __tablename__ = "payment_links"
    __table_args__ = (UniqueConstraint("provider", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(Text)
    amount: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | paid | cancelled
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Voucher(Base):
    """Money paid or received without an invoice or bill (Tally-style vouchers).
    payment: cash/bank account is credited, each line debited (expenses, advances to suppliers).
    receipt: cash/bank account is debited, each line credited (other income, advances from customers).
    contra:  money moved between cash and bank; one line, the account it goes to."""
    __tablename__ = "vouchers"
    __table_args__ = (UniqueConstraint("org_id", "number"), Index("ix_vouchers_org_date", "org_id", "date"))
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(10))  # payment | receipt | contra
    number: Mapped[str] = mapped_column(String(30))
    date: Mapped[date] = mapped_column(Date)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    cash_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    amount: Mapped[int] = mapped_column(BigInteger)  # base currency, minor units
    method: Mapped[str | None] = mapped_column(String(30))
    reference: Mapped[str | None] = mapped_column(String(100))
    narration: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void
    journal_entry_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    contact: Mapped[Contact | None] = relationship()
    cash_account: Mapped[Account] = relationship()
    lines: Mapped[list["VoucherLine"]] = relationship(
        back_populates="voucher", cascade="all, delete-orphan", order_by="VoucherLine.id")


class VoucherLine(Base):
    __tablename__ = "voucher_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    voucher_id: Mapped[int] = mapped_column(ForeignKey("vouchers.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    amount: Mapped[int] = mapped_column(BigInteger)
    description: Mapped[str | None] = mapped_column(Text)
    voucher: Mapped[Voucher] = relationship(back_populates="lines")
    account: Mapped[Account] = relationship()
