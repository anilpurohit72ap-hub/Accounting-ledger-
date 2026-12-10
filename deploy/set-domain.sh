#!/bin/sh
# Switch the app to your own domain, with HTTPS.   bash deploy/set-domain.sh meraledger.in
# First point the domain's DNS "A" record to this server's IP and wait until it works.
set -e
NEW=$(echo "${1:-}" | tr '[:upper:]' '[:lower:]' | sed 's|^https\?://||; s|/.*$||')
[ -n "$NEW" ] || { echo "Usage: bash deploy/set-domain.sh yourdomain.in"; exit 1; }
cd "$(dirname "$0")"
MYIP=$(curl -s -m 5 http://169.254.169.254/metadata/v1/interfaces/public/0/ipv4/address || curl -s -m 5 https://api.ipify.org)
DNSIP=$(getent ahostsv4 "$NEW" | awk 'NR==1{print $1}')
if [ "$DNSIP" != "$MYIP" ]; then
  echo "$NEW points to '${DNSIP:-nothing}', not to this server ($MYIP)."
  echo "Add an A record for $NEW -> $MYIP at your domain company, wait 10-30 minutes, then run this again."
  exit 1
fi
cp .env ".env.before-$NEW"
sed -i "s|^DOMAIN=.*|DOMAIN=$NEW|" .env
docker compose -f docker-compose.droplet.yml up -d
echo "Done. In a minute or two the app is at https://$NEW  (the old address stops working)."
