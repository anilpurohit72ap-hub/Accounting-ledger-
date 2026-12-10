#!/bin/sh
# Short command for phones: fills this server's app with demo data for testers.
#   cd /root/ledger && bash deploy/demo.sh
cd "$(dirname "$0")/.." || exit 1
DOMAIN=$(grep '^DOMAIN=' deploy/.env | cut -d= -f2)
python3 scripts/seed_demo.py "https://$DOMAIN"
