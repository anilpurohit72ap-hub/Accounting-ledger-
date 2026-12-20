#!/bin/bash
# Keeps a Droplet on the newest version from GitHub, with nothing to type.
#
#   deploy/auto-update.sh              update now if GitHub has a newer version
#   deploy/auto-update.sh --install    check every night at 03:15 India time (21:45 UTC)
#   deploy/auto-update.sh --uninstall  stop the nightly check
#   deploy/auto-update.sh --status     show the last runs
#
# Each update: save a copy of the database, take the new code, rebuild, and check that the app
# answers. If it does not, put the old code AND the saved database back, so the shop keeps working;
# that version is then skipped until a newer one appears. Log: /var/log/ledger-update.log
set -uo pipefail

DEPLOY="$(cd "$(dirname "$0")" && pwd)"
DIR="$(dirname "$DEPLOY")"
LOG=/var/log/ledger-update.log
SKIP="$DIR/.git/ledger-bad-version"   # inside .git: never part of the code
CRON="45 21 * * * $DEPLOY/auto-update.sh >> $LOG 2>&1"
compose() { docker compose -f "$DEPLOY/docker-compose.droplet.yml" "$@"; }
rebuild() { compose build --quiet app && compose up -d --quiet-pull; }
say() { echo "$(date '+%F %T') $*"; }

case "${1:-}" in
  --install)
    { crontab -l 2>/dev/null | grep -vF "$DEPLOY/auto-update.sh" || true; echo "$CRON"; } | crontab - \
      || { say "Could not set the nightly schedule (is cron installed?)."; exit 1; }
    touch "$LOG"
    say "Auto-update is on: every night at 03:15 India time. Log: $LOG"
    exit 0 ;;
  --uninstall)
    { crontab -l 2>/dev/null | grep -vF "$DEPLOY/auto-update.sh" || true; } | crontab - \
      || { say "Could not change the schedule (is cron installed?)."; exit 1; }
    say "Auto-update is off."
    exit 0 ;;
  --status)
    crontab -l 2>/dev/null | grep -qF "$DEPLOY/auto-update.sh" && echo "Auto-update: on (03:15 India time)" || echo "Auto-update: off"
    echo "Version: $(git -C "$DIR" log -1 --format='%h %s (%cd)' --date=short)"
    tail -n 15 "$LOG" 2>/dev/null
    exit 0 ;;
  "") ;;
  *) echo "Usage: $0 [--install | --uninstall | --status]"; exit 2 ;;
esac

# keep the log small
if [ -f "$LOG" ] && [ "$(wc -l < "$LOG")" -gt 2000 ]; then tail -n 1000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"; fi

# one run at a time
exec 9>/tmp/ledger-update.lock
flock -n 9 || { say "Another update is running."; exit 0; }

cd "$DIR" || exit 1
if ! git fetch -q origin main; then say "Could not reach GitHub; will try again tomorrow."; exit 1; fi
OLD=$(git rev-parse HEAD)
NEW=$(git rev-parse origin/main)
if [ "$OLD" = "$NEW" ]; then say "Up to date ($(git log -1 --format=%h))."; exit 0; fi
if [ -f "$SKIP" ] && [ "$(cat "$SKIP")" = "$NEW" ]; then say "Skipping ${NEW:0:7}: it failed before. Waiting for a newer version."; exit 0; fi
if ! git merge-base --is-ancestor HEAD origin/main || ! git diff --quiet HEAD; then
  say "Files on this server were changed by hand; not updating. See: git -C $DIR status"
  exit 1
fi

say "Updating ${OLD:0:7} -> ${NEW:0:7}"
STAMP=$(date +%Y%m%d-%H%M%S)
DUMP="pre-update-$STAMP.dump"
if ! compose exec -T db sh -c "pg_dump -U ledger -Fc ledger > /backups/$DUMP"; then
  say "Could not save the database; not updating."
  exit 1
fi
find "$DEPLOY/backups" -name 'pre-update-*.dump' -mtime +14 -delete 2>/dev/null

healthy() {
  for _ in $(seq 1 36); do  # up to 3 minutes for migrations and start-up
    if compose exec -T app python -c "import sys, urllib.request as u; sys.exit(0 if b'\"ok\"' in u.urlopen('http://127.0.0.1:8000/api/health', timeout=5).read() else 1)" >/dev/null 2>&1; then
      return 0
    fi
    sleep 5
  done
  return 1
}

if git merge -q --ff-only origin/main && rebuild && healthy; then
  rm -f "$SKIP"
  docker image prune -f >/dev/null 2>&1
  say "Updated to ${NEW:0:7}: $(git log -1 --format=%s)"
  exit 0
fi

say "New version did not start. Putting back ${OLD:0:7} and the database saved at $STAMP."
echo "$NEW" > "$SKIP"
git reset -q --hard "$OLD"
compose stop app
# empty the database first, so tables the new version added do not linger
compose exec -T -e PGOPTIONS='-c client_min_messages=warning' db sh -c "psql -q -U ledger -d ledger -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;' && pg_restore -U ledger -d ledger --no-owner /backups/$DUMP" \
  || say "Warning: database restore reported problems; check the app."
if rebuild && healthy; then
  say "Back on ${OLD:0:7}; the app is working."
else
  say "PROBLEM: the old version did not start either. Database copy: $DEPLOY/backups/$DUMP"
fi
exit 1
