# Putting Ledger online on DigitalOcean

DigitalOcean has a **Bangalore (BLR1)** data centre, so data can stay in India. There are two ways:

| | Option 1: one server (Droplet) | Option 2: App Platform + Managed Database |
|---|---|---|
| Who looks after the server | You (about 15 minutes of commands, then little) | DigitalOcean |
| Cost per month (check current prices) | about **$7** (~₹650, plus GST): $6 server + $1.20 weekly server backups | about **$20** (~₹1,750, plus GST): ~$5 app + ~$15 database |
| Database backups | Daily backup script, already written (step 7); copy them off the server yourself | Daily backups and point-in-time recovery included |
| Domain needed | No: a free `xx-xx-xx-xx.sslip.io` address works, with HTTPS | No: you get a `.ondigitalocean.app` address |
| Good for | Test copy, first few customers | Real customers, less maintenance |

Prices change, so check digitalocean.com/pricing before you pay. Indian accounts are usually
charged GST at 18% on top; see DigitalOcean's "India Tax Information" page.

**Account and payment.** Sign up at digitalocean.com with email or GitHub.
- DigitalOcean takes credit or debit cards and PayPal. With an Indian card, turn on
  "international / online transactions" in your bank's app first.
- It may make a small charge, or ask for a prepayment, to check the card.
- If a card is refused, try a credit card instead of a debit card, or PayPal, or contact
  DigitalOcean billing support.
- **Set a billing alert** at Billing → Billing alerts, for example $15, so a mistake can't run up
  a big bill.

---

## Option 1: one server (Droplet), cheapest

### Easiest way: let the server set itself up (about 2 minutes of clicks)

1. **Create → Droplets** and choose:
   - Region **Bangalore (BLR1)**.
   - Image **Ubuntu 24.04 LTS**.
   - Size **Basic → Regular → $6/month**.
   - Tick **Enable backups**.
   - Authentication: **Password**, with a strong one saved in your password manager, or an SSH
     key.
2. Open **Advanced options** → tick **Add initialization scripts (free)**. Paste the whole of
   [`deploy/droplet-setup.sh`](../deploy/droplet-setup.sh) into the box. On GitHub, open the
   file, click **Raw**, then select all and copy.
3. Click **Create Droplet** and note its IP, for example `139.59.10.20`.
4. Wait **5–10 minutes**, then open `https://139-59-10-20.sslip.io/api/health` (your IP, with
   dashes). It should show `{"status":"ok"}`, and the app is at `https://139-59-10-20.sslip.io`.
5. **Save the secrets.**
   - Open the Droplet in DigitalOcean → **Access** → **Launch Droplet Console**. This is a
     terminal in the browser, so no SSH program is needed.
   - Run `cat /root/LEDGER.txt` and then `cat /root/ledger/deploy/.env`.
   - Copy the `.env` lines into your password manager.
6. Load the demo data (DEPLOY.md step 5).

The script installs Docker and turns on the firewall. It creates random passwords on the server
and starts the database, the app and HTTPS. It also schedules the daily backup. If the health
page doesn't open after 15 minutes, check the progress log in the console with
`tail -50 /var/log/ledger-setup.log`.

The steps below do the same by hand. They are useful if you want to see each step, or for a
server made some other way.

### By hand

The files for this are in the `deploy/` folder. This setup was tested end to end: start,
demo data, backup, and restore of that backup.

**1. Create the Droplet.** Go to **Create → Droplets** and choose:
- Region: **Bangalore (BLR1)**.
- Image: **Ubuntu 24.04 LTS**.
- Size: **Basic → Regular → $6/month (1 GB RAM)**.
- **Enable backups** (weekly, +20%).
- Authentication: **SSH key**, which is safer. A strong root password also works.

Click **Create** and note the IP address, for example `139.59.10.20`.

**2. Log in to the server.** On Windows use PowerShell; on Mac or Linux use Terminal:

```bash
ssh root@139.59.10.20
```

**3. Install Docker and set up the firewall** (copy and paste the whole block):

```bash
apt update && apt install -y docker.io docker-compose-v2 git
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable
fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

The last two lines add 1 GB of swap so the small server doesn't run out of memory.

**4. Get the app:**

```bash
git clone https://github.com/anilpurohit72ap-hub/Accounting-ledger-.git ledger
cd ledger/deploy
cp .env.example .env
openssl rand -hex 32   # run twice: one result for POSTGRES_PASSWORD, one for SECRET_KEY
nano .env
```

In `.env`:
- `DOMAIN`: your IP with dashes and `.sslip.io`, for example `139-59-10-20.sslip.io`. Or your
  own domain, if its DNS "A record" already points to this IP.
- `POSTGRES_PASSWORD` and `SECRET_KEY`: the two random values.

Save with Ctrl+O, Enter, then Ctrl+X.

**Copy `.env` somewhere safe as well, such as a password manager.** If `SECRET_KEY` is lost,
saved payment-gateway keys and two-step sign-in stop working.

**5. Start it:**

```bash
docker compose -f docker-compose.droplet.yml up -d --build
```

The first start takes 3–5 minutes. Then open `https://139-59-10-20.sslip.io/api/health`. It
should show `{"status":"ok"}`. Caddy gets the HTTPS certificate by itself, which can take a
minute.

**6. Load demo data** for testers, from your own computer (see DEPLOY.md step 5):

```bash
python3 scripts/seed_demo.py https://139-59-10-20.sslip.io
```

**7. Daily database backup at 2:30 am:**

```bash
(crontab -l 2>/dev/null; echo "30 2 * * * /root/ledger/deploy/backup.sh") | crontab -
```

Backups go to `/root/ledger/deploy/backups/` and are kept for 14 days. Now and then, copy them
to your computer:

```bash
scp -r root@139.59.10.20:/root/ledger/deploy/backups ./ledger-backups
```

**Restore a backup** (this replaces all current data):

```bash
cd /root/ledger/deploy
docker compose -f docker-compose.droplet.yml stop app
docker compose -f docker-compose.droplet.yml exec -T db sh -c \
  'dropdb -U ledger ledger && createdb -U ledger ledger && pg_restore -U ledger -d ledger /backups/ledger-YYYY-MM-DD.dump'
docker compose -f docker-compose.droplet.yml start app
```

**8. Updating to a new version:**

```bash
cd /root/ledger && git pull && cd deploy && docker compose -f docker-compose.droplet.yml up -d --build
```

Database changes are applied automatically when the app starts. Take a backup first
(`./backup.sh`).

**Automatic updates (recommended).** Servers set up with `droplet-setup.sh` after December 2026 do
this already. On an older server, run once (it also updates now):

```bash
cd /root/ledger && git pull && cd deploy && ./backup.sh && docker compose -f docker-compose.droplet.yml up -d --build && ./auto-update.sh --install
```

Every night at 03:15 India time (21:45 UTC) `deploy/auto-update.sh` checks GitHub. When there is a
new version it saves a copy of the database (`backups/pre-update-*.dump`, kept 14 days), installs
the new code and checks that the app answers. If it does not, it puts back the old code **and**
the saved database, and skips that version until a newer one appears. It never touches `.env`, and
it refuses to update if files on the server were edited by hand.

- See what happened: `/root/ledger/deploy/auto-update.sh --status` (log: `/var/log/ledger-update.log`)
- Update right now: `/root/ledger/deploy/auto-update.sh`
- Turn it off: `/root/ledger/deploy/auto-update.sh --uninstall`

From a phone: the DigitalOcean web console may not accept typing on phones. Use an SSH app such as
Termius (free): host = the Droplet's IP, user `root`, the root password (Droplet → Access → Reset
root password, if you do not have it), then paste the command.

**Useful commands**
- See app logs: `docker compose -f docker-compose.droplet.yml logs -f app`
- Restart: `docker compose -f docker-compose.droplet.yml restart`
- Ubuntu installs security updates by itself. Reboot about once a month with `reboot`; the
  app starts again on its own.

---

### Using your own domain

1. Buy a domain from a registrar such as GoDaddy, Hostinger, BigRock or Namecheap.
2. In the registrar's **DNS** settings, add an **A record**:
   - Name / Host: `@`
   - Value / Points to: your Droplet's IP
   - TTL: the lowest offered

   If you also want `www`, add a second A record with Name `www` and the same IP.
3. Wait 10–30 minutes. Then, in the Droplet console:

```bash
cd /root/ledger && git pull && bash deploy/set-domain.sh yourdomain.in
```

The script checks that the domain already points to this server before switching, and keeps
the old settings as `deploy/.env.before-yourdomain.in`. HTTPS for the new domain is set up by
itself within a minute or two, and the old `sslip.io` address stops working.

---

## Option 2: App Platform + Managed Database (DigitalOcean runs it)

**1. Create the database first.** Go to **Create → Databases** and choose:
- **PostgreSQL 16**.
- Region **Bangalore (BLR1)**.
- The smallest plan (about $15/month, 1 GB RAM).
- Name it `ledger-db`.

Wait until it shows **Online** (about 5 minutes). Use a managed database, not App Platform's
cheaper "development database": the development database has no backups.

**2. Create the app.** Go to **Create → App Platform** → **GitHub**, allow access to the
`Accounting-ledger-` repository, choose branch `main` and tick **Autodeploy**. DigitalOcean
finds the `Dockerfile` by itself.

**3. Settings on the next screens:**
- **Region:** Bangalore if offered, otherwise Singapore. Put the app in the same region as the
  database.
- **Instance size:** the smallest Basic one (about $5/month, 512 MB).
- **HTTP port:** `8000`.
- **Health check path:** `/api/health`.
- **Attach the database.** Under **Add resource → Database → Previously created**, choose
  `ledger-db`. This adds the database address and lets the app reach the database.
- **Environment variables:**

| Key | Value | Encrypt |
|---|---|---|
| `DATABASE_URL` | `${ledger-db.DATABASE_URL}` | |
| `SECRET_KEY` | 32+ random characters, for example from `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` | yes |
| `APP_URL` | `${APP_URL}` | |

Save `SECRET_KEY` somewhere safe too, and never change it.

**4. Create.** The first build takes about 5–10 minutes. Open the `https://….ondigitalocean.app`
address and check `/api/health`.

**5. Continue** with demo data (DEPLOY.md step 5) and email (DEPLOY.md step 6). Every push to
`main` deploys again by itself.

- **Database firewall.** On the database's **Settings → Trusted sources**, keep only the app.
  Attaching the app in step 3 usually does this.
- **Backups.** These are automatic: daily, with point-in-time recovery for the last 7 days.
  Restore from the database's **Backups** tab.

---

## After testing

- **Delete what you don't need,** because billing runs while things exist even if nobody uses
  them. For a Droplet: Droplet → Destroy. For App Platform: delete the app and the database.
- **Before real customers,** see "Before real customers use it" in [DEPLOY.md](DEPLOY.md):
  - Your own domain.
  - Email that is actually sent.
  - A backup you have restored once.
  - Terms of service and a privacy policy.
  - The fixes from the security test and the CA review.
