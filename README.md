# Ledger: small-business accounting for the US and India

A multi-tenant, double-entry accounting system with a built-in web app that installs on phones and
desktops. One login can manage several businesses, and each business keeps its own isolated books.

## Features

| Area | What you get |
|---|---|
| **Ledger** | Double-entry journal with enforced debits = credits, integer minor-unit money (no float errors), reversals instead of deletes, period lock, year-end close into retained earnings |
| **Chart of accounts** | Country templates: US small-business chart and an India Schedule III-style chart (Sundry Debtors/Creditors, Input/Output CGST/SGST/IGST, reverse-charge GST, TDS, TCS) |
| **Sales** | Invoices, quotes/estimates (accept, decline, convert to invoice), credit notes (applied to invoices or refunded), recurring invoices (weekly to yearly, auto-approve and auto-email), amount in words |
| **Purchases** | Bills and debit notes, TDS deduction on bills (194C/194J/194I/194H/194Q), TCS charged by sellers, round-off |
| **Vouchers** | Tally-style payment, receipt and contra vouchers for money paid or received without a bill or invoice (rent, wages, electricity, advances to suppliers or from customers, cash deposited in or withdrawn from the bank); split across several accounts, printable with signature lines, voided by a reversing entry |
| **Products & inventory** | Saved products and services that fill invoice lines; stock items with weighted-average cost, cost of goods sold, returns, stock adjustments, opening stock, reorder alerts, a Stock screen with on-hand quantity, average cost and value |
| **Banking** | Import CSV or OFX/QFX statements (duplicates skipped), suggested matches, record invoice/bill payments (full or part) from a statement line, bank rules with auto-match, bank reconciliation report |
| **India GST** | CGST+SGST vs IGST from place of supply, GSTIN validation, input tax credit (blocked without a vendor GSTIN), GSTR-1 JSON for the GST portal, GSTR-3B with legal set-off order, e-invoice (IRN schema 1.1) JSON, TDS deducted by customers |
| **Reverse charge (RCM)** | Bills where you pay the GST (posted to GST Payable - Reverse Charge, with matching input credit), sales where the customer pays it (no output tax, "Tax payable on reverse charge" on the invoice), GSTR-1 `rchrg`, GSTR-3B 3.1(d) and 4(A)(3) with reverse-charge tax kept in cash payable |
| **TCS** | Income-tax TCS (s.206C: scrap, timber, minerals, liquor, tendu leaves, motor vehicles over ₹10 lakh) on invoices, quotes and bills; GST TCS (s.52) deducted by e-commerce marketplaces when you record their payout; TCS report with buyer PANs for Form 27EQ |
| **E-way bills** | Flags goods invoices over ₹50,000, transport details (mode, distance, vehicle or transporter ID, LR number), e-way bill JSON for the portal's bulk upload (one invoice or many), register of invoices with status, e-way bill number shown on the invoice |
| **US** | Sales tax per jurisdiction, 1099-NEC vendor report (card and PayPal payments excluded), EIN validation |
| **Multi-currency** | Invoice or bill in USD/EUR/GBP/…; realized FX gain/loss posted on payment and on credit application |
| **Get paid** | Email invoices and quotes (SMTP), online payment links through **your own** Stripe or Razorpay account, with signed webhooks that record the payment automatically |
| **WhatsApp sharing** | One tap sends an invoice, quote or credit note on WhatsApp with a private view-only link (`/i/<token>`); the customer opens it without an account, prints or saves a PDF and can pay online. Links can be turned off any time; search engines are told not to index them |
| **Hindi** | Switch the screens between English and हिंदी (sign-in page, menu and every main screen). Printed invoices stay in English for customers and tax officers |
| **Reports** | Dashboard, Profit & Loss, Balance Sheet, Cash Flow (indirect), Trial Balance, General Ledger, AR/AP aging, tax summary and GST registers, stock, bank reconciliation |
| **Security** | Roles (owner/admin/accountant/viewer), bcrypt passwords, sign-in rate limit, two-step sign-in (authenticator app + recovery codes), password reset by email, sign out everywhere, encrypted gateway keys, audit log |
| **Platform** | PostgreSQL (or SQLite for development), Alembic migrations run on start-up, installable web app (PWA), works on phones |

## Run it locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000. Create an account, then add a business (US or India).
Interactive API docs are at http://localhost:8000/docs.

By default data goes to `ledger.db` (SQLite) and a random `SECRET_KEY` is created in `.secret_key`.
For production use PostgreSQL and set your own key:

```bash
export DATABASE_URL="postgresql+psycopg://user:pass@localhost:5432/ledger"
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
```

Keep `SECRET_KEY` safe and unchanged: it signs sign-in tokens and encrypts payment-gateway keys and
two-step sign-in secrets. Changing it signs everyone out and makes saved gateway keys unreadable.

### Settings (environment variables)

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Database connection (default SQLite `ledger.db`) |
| `SECRET_KEY` | At least 32 characters (see above) |
| `APP_URL` | Public address, e.g. `https://books.example.com`. Used in password-reset emails and payment webhooks |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS` | Outgoing email. Without `SMTP_HOST`, emails are written to the server log instead of sent |
| `RUN_SCHEDULER`, `SCHEDULER_INTERVAL_SECONDS` | Background job for recurring invoices (on by default, every 15 minutes) |
| `TOKEN_TTL_MINUTES` | How long a sign-in lasts |

### Online payments

Each business connects its own Stripe or Razorpay account in **Settings → Online payments**. Then add
the webhook URL shown there in the provider's dashboard (Stripe event `checkout.session.completed`;
Razorpay event `payment_link.paid`). The server must be reachable on the internet at `APP_URL` for
webhooks to arrive.

## Run with Docker (app + PostgreSQL)

```bash
SECRET_KEY=change-me-to-a-long-random-string docker compose up --build
```

## Database migrations

The schema is managed with Alembic and upgraded automatically when the server starts (several
workers starting together are safe). Databases created by earlier versions, before migrations
existed, are upgraded in place without losing data. After changing `app/models.py`:

```bash
alembic revision --autogenerate -m "describe the change"
```

## Tests

```bash
pytest -q
createdb ledger_test
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/ledger_test pytest -q
```

The suite checks that the ledger always agrees with the documents behind it (receivables, payables
and stock), and covers taxes, GST returns, banking, inventory, credit notes, recurring invoices,
security, payment webhooks and migrations. `tests/test_concurrency.py` runs only on PostgreSQL: it
checks that parallel requests get unique, gap-free numbers and cannot overpay an invoice.

## Project layout

```
app/
  main.py               App start-up, migrations, scheduler, error handling
  models.py             Database tables (SQLAlchemy)
  schemas.py            API request/response models
  migrations/           Alembic migrations
  services/
    ledger.py           Posting engine: balancing, numbering, reversal, period lock, audit
    documents.py        Invoices, bills, quotes, credit/debit notes, payments, FX
    inventory.py        Stock movements and weighted-average cost
    recurring.py        Recurring invoice schedules
    banking.py          Statement import, matching, rules, reconciliation
    compliance.py       GSTR-1, GSTR-3B, e-invoice and e-way bill JSON, TCS report, 1099, cash flow, year-end close
    payment_links.py    Stripe / Razorpay links and webhooks
    email.py            Email delivery and document emails
    crypto.py           Encryption at rest, TOTP
    tax.py              US sales tax + India GST engine
    reports.py          Financial statements and registers
    localization.py     States, GST codes, charts of accounts, tax rates, TDS sections
  routers/              REST endpoints
  static/               Web app (plain HTML/CSS/JS, no build step) and PWA files
tests/
```

## Putting it online

Step-by-step for Render (one click with `render.yaml`), Railway or any Docker host, plus a demo-data
script for testers: [docs/DEPLOY.md](docs/DEPLOY.md).

## Testing

Test results so far, a scope document for security testers, an accuracy checklist for a
chartered accountant or CPA, and an ease-of-use test script are in [docs/TESTING.md](docs/TESTING.md).

## What is not included, and why

These are common in commercial products but need outside contracts, licences or paid data feeds,
so they cannot be shipped in the code alone:

- **Payroll.** Salary, PF/ESI/professional tax (India) and federal/state withholding (US) change
  often and carry legal liability. Use a payroll provider and post its summary as a journal entry.
- **Live bank feeds.** Plaid (US) and the Account Aggregator network (India) need a commercial
  agreement and, for India, a regulated FIU registration. Statement import covers the same workflow.
- **Direct GST filing, live e-invoice IRN and live e-way bill numbers.** Filing through the GST
  system, generating an IRN or getting an e-way bill number by API needs a licensed GST Suvidha
  Provider (GSP). The app produces the JSON files you upload on the portals instead, and you type
  the e-way bill number back in.
- **Automatic US sales-tax rates by address.** Needs a paid rate service (Avalara, TaxJar, etc.).
  Enter the combined rate for each place you collect tax.
- **Native iOS/Android apps.** The web app installs on phones from the browser instead.

## Before real customers use it

- **Tax rules change.** The default GST slabs (0/5/18/40%) follow the 2025 rationalisation; the 1099
  threshold is $2,000 from tax year 2026. Have a CA (India) or CPA (US) review the set-up before launch.
- Not yet tracked: blocked credits (s.17(5)), budgets, multi-currency bank accounts.
- Reverse-charge input credit is booked when the bill is approved; the law allows it once the tax
  is paid, which in practice is the same GSTR-3B.
- The e-way bill limit is ₹50,000 in most states; a few states use other limits for movement
  inside the state. Check yours.
- TCS rates follow the Income-tax Act as of 2025 (s.206C(1H) on all sales was withdrawn from
  April 2025). The higher rate where the buyer has no PAN is not applied automatically.
- Run it behind HTTPS, back up the database daily, and keep `SECRET_KEY` in a secrets manager.
