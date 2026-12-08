#!/bin/sh
# Daily database backup kept on the server for 14 days. Run from cron (see docs/DEPLOY-DIGITALOCEAN.md).
# Also copy the backups off the server now and then: a backup on the same machine does not survive losing it.
set -e
cd "$(dirname "$0")"
docker compose -f docker-compose.droplet.yml exec -T db sh -c 'pg_dump -U ledger -Fc ledger > /backups/ledger-$(date +%F).dump'
find backups -name 'ledger-*.dump' -mtime +14 -delete
