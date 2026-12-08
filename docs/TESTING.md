# Testing Ledger: results so far and packs for outside testers

This file has four parts:

1. What has already been tested, and the results.
2. A scope document to send to a security tester (pentest).
3. A checklist for a chartered accountant (India) or CPA (US) to test accuracy.
4. A script for testing ease of use with real users.

Give every outside tester a **separate test copy** of the app with made-up data. Never give
them a copy that holds real customer data.

---

## 1. Tests already done (December 2026, version 0.4.x)

| Check | Tool | Result |
|---|---|---|
| Automated tests | pytest, 81 tests, on SQLite and PostgreSQL 16 | All pass |
| Known security issues in libraries | pip-audit | None found |
| Static security scan of the Python code | Bandit | No findings |
| Passive scan of the web app | OWASP ZAP baseline | No failures. Three informational notes (see below) |
| Active, signed-in scan of the whole API | OWASP ZAP API scan, ~16,000 requests | No injection, access-control or other security failures. It found inputs that crashed the server; these are now fixed (below) |
| Accessibility on 17 screens and dialogs | axe-core (the engine Lighthouse uses), WCAG 2 A/AA rules | No violations after the fixes below |
| Performance and best practices, sign-in page | Lighthouse | Performance 88, best practices 100 |
| End-to-end flows in a real browser | Playwright, two walkthroughs with 25 checks in total (India and US businesses, phone layout) | All pass, no browser console errors |

**Fixed because of these scans**

- **Security headers added** to every response:
  - Content-Security-Policy that allows scripts only from the app's own site. The web app had
    its inline click handlers removed so that this policy could be strict.
  - X-Frame-Options (stops the app being framed for clickjacking) and X-Content-Type-Options.
  - Referrer-Policy and Permissions-Policy.
  - Strict-Transport-Security when the app is served over HTTPS.
  - `Cache-Control: no-store` on API answers.
- **Server crashes on bad input** (HTTP 500) now return a clear 400 error. The inputs were huge ID
  numbers, a tax-rate name over 100 characters, and text containing NUL characters.
- **Accessibility:**
  - Every form label is now linked to its field.
  - Fields inside tables are named after their column.
  - Pages have a main landmark.
  - Links inside sentences are underlined.

**Accepted findings**

- *CSP: style-src 'unsafe-inline'.* The screens use `style="..."` attributes. Scripts are still
  blocked, which is the important part; inline styles carry far less risk.
- *Suspicious comments* and *Modern web application.* These are informational only.

**How to repeat these scans** (start the app on a throwaway database first):

```bash
pip install pip-audit bandit && pip-audit -r requirements.txt && bandit -r app -ll
docker run --rm --network host zaproxy/zap-stable zap-baseline.py -t http://localhost:8000/
# signed-in API scan: give ZAP a bearer token (replacer rule on the Authorization header) and
# remove /api/auth/logout-all, /change-password and /2fa/* from openapi.json, or the scan signs itself out
```

---

## 2. Security test scope (send this to the pentest firm)

**What it is.** A multi-tenant accounting web app for small businesses. Users sign in and may
belong to several businesses ("organizations"), each with roles owner / admin / accountant / viewer.
It is built with FastAPI, PostgreSQL and a single-page web app.

**In scope** (test copy only): `https://<test-host>/`, the API at `/api/*`, and the
payment webhooks at `/api/webhooks/{stripe|razorpay}/{org_id}`.

**Accounts provided.** Two separate businesses, A and B, each with an owner, an accountant and a
viewer. Two-step sign-in is turned on for one of the owners.

**Please focus on:**
1. **Tenant isolation.** Can any user of business A read or change anything belonging to
   business B? Try every ID in URLs and request bodies.
2. **Role checks.** Can a viewer change data? Can an accountant manage members, payment gateways
   or the lock date?
3. **Sign-in:**
   - Password reset tokens.
   - Two-step sign-in (TOTP and recovery codes).
   - Session revocation ("sign out everywhere", password change).
   - The rate limits.
4. **Ledger integrity.** Can approved or locked entries be changed, or totals made not to balance
   (rounding, negative amounts, currency rates, concurrent requests)?
5. **Webhooks.** Can a payment be faked, replayed, or applied to the wrong invoice or business?
6. **Stored data.** Are payment-gateway keys and two-step secrets readable anywhere? They are
   stored encrypted.
7. **Injection through generated files:**
   - CSV import.
   - E-invoice, e-way bill and GSTR JSON.
   - Emailed invoices.
   - Printed pages.

**Out of scope:**
- Denial-of-service or load testing.
- Social engineering.
- The hosting provider's infrastructure.
- Real Stripe or Razorpay accounts (use their test modes).

**Rules.** Test only the hosts above, in the agreed window. Stop and report at once if you
reach real personal or financial data.

**Report wanted.** Each finding with severity (CVSS), steps to reproduce, and a fix. Please retest
after the fixes.

**Who to use.** In India, a CERT-In empanelled auditor (the list is on cert-in.org.in). In the
US, a firm whose testers hold OSCP or CREST qualifications.

---

## 3. Accuracy checklist for a chartered accountant / CPA

Enter each scenario in a fresh test business. Then compare the app's figures with your own
working. Note every difference, however small.

**General ledger (both countries)**
- [ ] Trial balance totals agree, and the balance sheet balances after every scenario below.
- [ ] Invoice → part payment → credit note → refund. Check receivables ageing.
- [ ] Bill → payment → debit note. Check payables ageing.
- [ ] Foreign-currency invoice paid at a different rate. Check the realised exchange gain or loss.
- [ ] Inventory: opening stock, purchase, sale, stock adjustment. Check cost of goods sold and
  stock value (weighted average).
- [ ] Bank import → matching → reconciliation report. The difference should be zero.
- [ ] Manual journal, recurring invoice, lock date. Posting before the lock date must be refused.
- [ ] Year-end close. Profit moves to retained earnings, and the next year opens correctly.
- [ ] Profit and loss and cash flow for a month, a quarter and a year.

**India**
- [ ] Intra-state sale (CGST + SGST) and inter-state sale (IGST). Check place-of-supply rules.
- [ ] Export (zero-rated) and nil-rated or exempt sale.
- [ ] Purchase from a registered vendor (input credit taken) and from an unregistered vendor (no
  input credit).
- [ ] Reverse charge purchase, such as legal fees or goods transport. Check that the tax is
  payable and the credit is taken; then check GSTR-3B 3.1(d) and 4(A)(3).
- [ ] Reverse charge sale (customer pays). There should be no output tax, and GSTR-1 should say
  `rchrg: Y`.
- [ ] GSTR-1 JSON. Upload it to the GST offline tool and check B2B, B2CL, B2CS, CDNR and HSN.
- [ ] GSTR-3B. Check the set-off order and the cash payable against your own calculation.
- [ ] TDS on a bill (194C, 194J, etc.) and TDS deducted by a customer.
- [ ] TCS on a scrap sale (206C(1)) and on a car above ₹10 lakh (206C(1F)). Check the TCS report
  and PANs.
- [ ] GST TCS deducted by a marketplace on its payout.
- [ ] E-invoice JSON. Validate it on the e-invoice sandbox (einv-apisandbox.nic.in).
- [ ] E-way bill JSON. Validate it with the e-way bill portal's bulk upload, or its sandbox.
- [ ] Round-off and amount in words (lakh and crore).

**US**
- [ ] Sales tax at a combined rate for two jurisdictions, and the tax summary report.
- [ ] 1099-NEC report. Check vendor totals, the threshold and missing TINs.

**Known limits** (README, "What is not included"):
- Blocked credits under s.17(5) are not tracked.
- E-way bill limits that differ by state are not applied.
- The higher TCS rate when the buyer has no PAN is not applied automatically.
- There is no payroll.

---

## 4. Ease-of-use test script

**Who.** Five to eight people who run or keep the books for a small business: shop owners,
freelancers and bookkeepers. In India, include someone who has used Tally or Vyapar, and someone
who mainly uses a phone.

**How.** Give one task at a time. Ask them to think aloud. Don't help unless they are stuck for
two minutes. Note the time taken and every hesitation. A session takes about 45 minutes.

**Tasks**
1. Create an account and set up your business. Use the real GSTIN format if you are in India.
2. Add a customer and a product.
3. Make an invoice for 3 units with GST, and send it to the customer.
4. The customer paid part of it into your bank. Record that payment.
5. Enter a bill from your supplier, and record that you paid it.
6. Import this bank statement (CSV provided) and match the lines.
7. How much profit did you make this month? How much GST do you owe?
8. On a phone: find an unpaid invoice and share a payment link.
9. Invite your accountant with access that cannot delete anything.

**Afterwards ask:**
- What was hardest?
- What did you expect to find but couldn't?
- How likely are you to recommend it, on a scale of 0 to 10?

You can also ask them to fill in the System Usability Scale (SUS) questionnaire.

**Where to find testers:**
- Through your own contacts.
- Through local trade associations.
- On paid services such as UserTesting, Maze, Lyssna or Userlytics. These can recruit by country
  and job.
