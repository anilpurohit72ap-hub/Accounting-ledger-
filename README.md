# Ledger: small-business accounting for the US and India

A multi-tenant, double-entry accounting system with a built-in web app.
One login can manage several businesses, and each business keeps its own isolated books.

## Features

| Area | What you get |
|---|---|
| **Ledger** | Double-entry journal with enforced debits = credits, integer minor-unit money (no float errors), reversals instead of deletes, period lock (closing date) |
| **Chart of accounts** | Country templates: US small-business chart and an India Schedule III-style chart (Sundry Debtors/Creditors, Input/Output CGST/SGST/IGST, TDS) |
| **Invoices & bills** | Draft → approve (gap-free numbers are given only on approval, as GST requires) → partial/paid → void lifecycle, multiple lines, due dates, printable/PDF invoice ("Tax Invoice" with GSTIN, HSN/SAC and place of supply for India) |
| **India GST** | Automatic CGST+SGST (intra-state) vs IGST (inter-state/export) from place of supply, GSTIN validation, input tax credit on bills, sales and purchase registers (basis for GSTR-1 and ITC reconciliation) |
| **US sales tax** | Custom rates per jurisdiction; tax on invoices is posted to Sales Tax Payable, and tax paid on bills is added to the expense |
| **Multi-currency** | Invoice or bill in USD/EUR/GBP/…; amounts converted to base currency; **realized FX gain/loss** posted on payment |
| **Payments** | Partial payments, multiple bank or cash accounts, UPI/ACH/wire/check methods, void payment |
| **Reports** | Dashboard, Profit & Loss (with gross profit), Balance Sheet (with prior-year/current-year earnings), Trial Balance, General Ledger, AR/AP aging, Tax summary |
| **Teams & security** | Roles (owner/admin/accountant/viewer), bcrypt passwords, JWT auth, strict tenant isolation, audit log of every change |
| **Fiscal years** | US: January–December, India: April–March |

## Run it locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
uvicorn app.main:app --reload
```

Open http://localhost:8000. Create an account, then add a business (US or India).
Interactive API docs are at http://localhost:8000/docs.

By default data goes to `ledger.db` (SQLite). For production use PostgreSQL:

```bash
export DATABASE_URL="postgresql+psycopg://user:pass@localhost:5432/ledger"
```

## Run with Docker (app + PostgreSQL)

```bash
SECRET_KEY=change-me-to-a-long-random-string docker compose up --build
```

## Tests

```bash
pytest -q
```

The tests cover balancing rules, US sales tax, GST intra/inter-state splits, the GST registers,
foreign-currency FX gain, voids, period lock, aging, balance-sheet integrity and tenant isolation/roles.

## Project layout

```
app/
  main.py               FastAPI app, error handling, static UI
  models.py             Database tables (SQLAlchemy)
  schemas.py            API request/response models
  services/
    ledger.py           Posting engine: balancing, numbering, reversal, period lock, audit
    documents.py        Invoices, bills, payments, FX gain/loss
    tax.py              US sales tax + India GST engine
    reports.py          Financial statements and registers
    localization.py     States, GST codes, charts of accounts, default tax rates, ID validation
  routers/              REST endpoints
  static/               Web app (plain HTML/CSS/JS, no build step)
tests/
```

## Important notes before real customers use it

- **Tax rules change.** The default GST slabs (0/5/18/40%) follow the 2025 rationalisation. US rates must be
  entered per jurisdiction. Have a CA (India) or CPA (US) review the tax set-up before launch.
- This is a **first version**, not yet a certified product. It does not file returns, generate IRN e-invoices, or calculate payroll.
- Database tables are created on startup. Add Alembic migrations before your first production schema change.

## Roadmap (suggested order)

1. **Database migrations** (Alembic), PostgreSQL in CI, rate limiting, email verification, password reset, 2FA
2. **Bank feeds and reconciliation**: CSV/OFX import, then Plaid (US) and Account Aggregator (India)
3. **India compliance**: e-invoicing (IRN/QR via the IRP), e-way bills, GSTR-1/3B JSON export, TDS/TCS, reverse charge, credit/debit notes, "amount in words"
4. **US compliance**: 1099 vendor tracking, automated sales-tax rates by address (e.g. Avalara/TaxJar), state filing reports
5. **Products**: items & inventory, recurring invoices, quotes/estimates, emailing invoices, online payments (Stripe / Razorpay)
6. **Scale and go global**: more countries via `localization.py` (VAT for UK/EU/UAE), data residency per region, a mobile app
7. Year-end close (move earnings into retained earnings), budgets, cash-flow statement, multi-currency bank accounts

## Testing against PostgreSQL

```bash
createdb ledger_test
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/ledger_test pytest -q
```

`tests/test_concurrency.py` runs only on PostgreSQL. It checks that parallel requests get unique,
gap-free document numbers and cannot overpay an invoice.
