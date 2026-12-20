#!/bin/bash
# Sets up Ledger on a fresh Ubuntu 24.04 DigitalOcean Droplet, with nothing to type.
#
# When creating the Droplet: Advanced options -> "Add initialization scripts (free)" -> paste this
# whole file. It runs once, as root, on first boot. After 5-10 minutes the app is at
#     https://<droplet-ip-with-dashes>.sslip.io      (for example https://139-59-10-20.sslip.io)
# Progress log on the server: /var/log/ledger-setup.log. Address and next steps: /root/LEDGER.txt
#
# It can also be run by hand on an existing Ubuntu server:  sudo bash droplet-setup.sh
set -euo pipefail
exec > >(tee -a /var/log/ledger-setup.log) 2>&1
echo "== Ledger setup started $(date)"

REPO="${LEDGER_REPO:-https://github.com/anilpurohit72ap-hub/Accounting-ledger-.git}"
DIR=/root/ledger
export DEBIAN_FRONTEND=noninteractive HOME=/root

# 1. Docker, git, firewall
apt-get -o DPkg::Lock::Timeout=600 update -q
apt-get -o DPkg::Lock::Timeout=600 install -y -q docker.io docker-compose-v2 git curl openssl
systemctl enable --now docker
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable

# 2. 1 GB of swap, so a small server does not run out of memory while building
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# 3. The app
[ -d "$DIR/.git" ] || git clone "$REPO" "$DIR"
cd "$DIR/deploy"

# 4. Settings: random passwords made here, on the server; they never leave it
if [ ! -f .env ]; then
  IP=$(curl -s -m 5 http://169.254.169.254/metadata/v1/interfaces/public/0/ipv4/address || true)
  [ -n "$IP" ] || IP=$(curl -s -m 5 https://api.ipify.org)
  umask 077
  cat > .env <<EOF
DOMAIN=${IP//./-}.sslip.io
POSTGRES_PASSWORD=$(openssl rand -hex 32)
SECRET_KEY=$(openssl rand -hex 32)
SMTP_HOST=
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=
EOF
fi
DOMAIN=$(grep '^DOMAIN=' .env | cut -d= -f2)

# 5. Start (database, app, HTTPS)
docker compose -f docker-compose.droplet.yml up -d --build

# 6. Daily database backup at 02:30 server time
CRON="30 2 * * * $DIR/deploy/backup.sh"
{ crontab -l 2>/dev/null | grep -vF "$DIR/deploy/backup.sh" || true; echo "$CRON"; } | crontab -

# 7. Nightly auto-update from GitHub at 03:15 India time (saves the database first, rolls back if
#    the new version does not start). Turn off with: deploy/auto-update.sh --uninstall
"$DIR/deploy/auto-update.sh" --install

cat > /root/LEDGER.txt <<EOF
Ledger is running at:  https://$DOMAIN
Health check:          https://$DOMAIN/api/health   (should show {"status":"ok"})

Settings and secrets:  $DIR/deploy/.env
  -> Copy this file's contents into a password manager NOW:   cat $DIR/deploy/.env
  -> Never change SECRET_KEY or POSTGRES_PASSWORD once there is data.

Backups (daily 02:30, kept 14 days): $DIR/deploy/backups/
Auto-update:              every night at 03:15 India time. Status: $DIR/deploy/auto-update.sh --status
Update right now:         $DIR/deploy/auto-update.sh
Manual update:            cd $DIR && git pull && cd deploy && ./backup.sh && docker compose -f docker-compose.droplet.yml up -d --build
App logs:                 cd $DIR/deploy && docker compose -f docker-compose.droplet.yml logs -f app
EOF
chmod 600 /root/LEDGER.txt
echo "== Ledger setup finished $(date): https://$DOMAIN"
