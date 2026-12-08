# Putting a test copy of Ledger online

This guide gets a **test copy** online for outside testers (security firm, chartered accountant,
trial users) in about 20 minutes, without using a terminal on a server.

Use made-up data only. Before real businesses put real money data in it, see "Before real
customers use it" at the end.

**What you need**
- The GitHub repository (you have it).
- A card for the hosting bill. Render is about $13 a month for the setup below, or free with the
  limits explained in step 2.
- Python 3.9 or newer on your computer, for loading the demo data (step 5).

---

## Option A: Render (recommended)

Render reads the `render.yaml` file in this repository. That file sets up the app and its
PostgreSQL database together.

**1. Create an account.** Go to render.com and sign up with GitHub. When asked, give Render
access to the `Accounting-ledger-` repository only.

**2. Create the app from the blueprint.**
- Click **New +** → **Blueprint** and choose the repository. Render shows "ledger" (web service)
  and "ledger-db" (PostgreSQL).
- Plans in `render.yaml`:
  - Web service: **Starter**, about $7 a month, always on.
  - Database: **Basic-256mb**, about $6 a month.
- For a short test only, you can change both to **Free** on this screen. The free app sleeps
  after 15 minutes without visitors (the next visit takes up to a minute), and the free database
  is **deleted after 30 days**.
- Region is **Singapore**, the closest to India. Pick Oregon or Virginia for US testers.
- Leave the SMTP fields empty for now (see step 6). Click **Apply**.

**3. Wait for the first deploy** (5–10 minutes). The app's page shows **Live** and an address
such as `https://ledger-xxxx.onrender.com`. Open it; the sign-in page should appear.

- **Don't touch the SECRET_KEY setting.** Render made it for you. Never change or delete it:
  saved payment-gateway keys and two-step sign-in would stop working, and everyone would be
  signed out.

**4. Check it.** Open `https://<your-address>/api/health`. It should show `{"status":"ok"}`.

**5. Load the demo data.** On your own computer:

```bash
git clone https://github.com/anilpurohit72ap-hub/Accounting-ledger-.git
cd Accounting-ledger-
python3 scripts/seed_demo.py https://<your-address>
```

This creates the following, and prints a password, an authenticator secret and recovery codes:
- Two businesses: "Demo Traders India" and "Demo Supplies US".
- Six users: an owner, an accountant and a viewer for each business.
- Invoices, bills, a reverse-charge bill, TCS, TDS and payments.

Save that output somewhere private. Run the script once only, on an empty copy.

**6. Email (optional for a test).** Without email settings, nothing is emailed: the app says
"Saved for …" and keeps the last few messages in memory only. That also means "Forgot password"
cannot reach anyone. To send real mail:
- In Render, open the app → **Environment** and fill in `SMTP_HOST`, `SMTP_USER`,
  `SMTP_PASSWORD` and `SMTP_FROM`.
- Any SMTP provider works, for example Brevo, Zoho Mail, Amazon SES, or Gmail with an
  app password.
- Port 587 is used by default. Add `SMTP_PORT` if your provider needs another port.

**7. Updates.** Every push to the `main` branch deploys again automatically. Database changes
are applied by the app itself when it starts.

---

## DigitalOcean (data in India, Bangalore)

See [DEPLOY-DIGITALOCEAN.md](DEPLOY-DIGITALOCEAN.md): one server for about $7 a month, or App Platform with a
managed database for about $20.

---

## Option B: Railway

1. Go to railway.com and sign in with GitHub. Click **New Project** → **Deploy from GitHub repo**
   and choose the repository. Railway finds the `Dockerfile` by itself.
2. In the same project, click **New** → **Database** → **PostgreSQL**.
3. Open the app service → **Variables** and add:
   - `DATABASE_URL` = `${{Postgres.DATABASE_URL}}`
   - `SECRET_KEY` = a random value of at least 32 characters. To make one, run
     `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`. Keep it forever, and never
     change it.
4. Open **Settings** → **Networking** → **Generate Domain**.
5. Continue from step 4 of Option A, using the Railway address.

---

## Any other host (a VPS, AWS, DigitalOcean, your own server)

The app is a standard Docker image. It needs:
- PostgreSQL 14 or newer.
- These settings:

| Setting | Required | Meaning |
|---|---|---|
| `DATABASE_URL` | yes | `postgresql://user:password@host:5432/dbname`. `postgres://` addresses work too |
| `SECRET_KEY` | yes | 32+ random characters. Never change it once real data exists |
| `APP_URL` | yes, except on Render or Railway | Public address, such as `https://books.example.com`. Used in emails and payment-link webhooks |
| `PORT` | no | Port to listen on (default 8000) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS` | no | Outgoing email (`SMTP_TLS`: `starttls` by default, or `ssl`) |
| `TOKEN_TTL_MINUTES` | no | How long a sign-in lasts (default 720 = 12 hours) |

Put it behind HTTPS (most hosts do this for you; on your own server use Caddy or nginx with
Let's Encrypt). For a single machine, `docker compose up -d` with the included
`docker-compose.yml` runs the app and PostgreSQL together; set `SECRET_KEY` and `APP_URL` in a
`.env` file next to it.

**Run one copy of the app only.** The sign-in rate limit and the recurring-invoice scheduler
live inside the app process. Two copies would each run the scheduler. Use a bigger machine
rather than more copies.

---

## Giving the test copy to testers

- **Security firm:** send the address, `docs/TESTING.md` part 2 (scope), and the demo users from
  step 5. Send passwords by a different channel from the address.
- **Chartered accountant / CPA:** send the address, the business A or B owner login, and
  `docs/TESTING.md` part 3. Ask them to use a new business for their own scenarios: **Switch
  business** → create one.
- **Ease-of-use testers:** they sign up themselves on the test copy and follow part 4.
- **Afterwards:** delete the test copy (in Render: the app and the database → Settings → Delete),
  or reset it. Testers' accounts and data should not live on.

---

## Before real customers use it

The test copy is not ready for real businesses until these are done:

1. **Backups.**
   - Use a paid database plan with daily backups and point-in-time recovery: Render Basic or
     higher, or Railway with backups on.
   - Do one test restore, so you know it works.
2. **Your own domain** with HTTPS, such as `books.yourname.com`. Set `APP_URL` to it.
3. **Email that is actually sent**, so password resets reach people (step 6). Set up SPF and DKIM
   for your domain.
4. **Where the data lives.**
   - For Indian businesses, consider a host with an India region: AWS Mumbai, Google Cloud
     Mumbai or Delhi, Azure Pune, or DigitalOcean Bangalore. Render has no India region.
   - Check your duties under the Digital Personal Data Protection Act, 2023.
   - For US businesses, a US region.
5. **Terms of service and a privacy policy**, written or reviewed by a lawyer.
6. **The fixes from the security test and the CA review** (docs/TESTING.md).
7. **Monitoring.**
   - Render and Railway alert you if `/api/health` fails.
   - Also add an uptime checker (for example UptimeRobot) on `https://<address>/api/health`.
