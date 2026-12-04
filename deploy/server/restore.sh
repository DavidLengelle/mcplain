#!/usr/bin/env bash
# Restores one backup folder on this server: it REPLACES the databases mcplain and umami. It asks the private age key,
# pasted without echo, kept in memory (/dev/shm) and erased at the end; it is never written on the disk of the server.
# The roles come back without password (pg_dumpall --no-role-passwords): migrate gives them their passwords from .env again.
# Usage, as root: deploy/server/restore.sh /var/backups/mcplain/<daily|weekly|predeploy>/<date>
# Guide: docs/deploy.fr.md (sauvegarde et restauration). Claude never runs it.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

fail() { echo "restore: $1" >&2; exit 1; }

FOLDER="${1:-}"
[ -n "$FOLDER" ] || fail "usage: deploy/server/restore.sh <backup folder>"
[ "$(id -u)" = "0" ] || fail "run it as root (sudo)"
for FILE in mcplain.dump.age umami.dump.age roles.sql.age commit.txt SHA256SUMS; do
    [ -f "$FOLDER/$FILE" ] || fail "$FOLDER/$FILE is missing"
done
(cd "$FOLDER" && sha256sum --check --quiet SHA256SUMS) || fail "the backup is damaged (SHA256SUMS)"

cd "$ROOT"
DOMAIN="$(sed -n 's/^MCPLAIN_DOMAIN=//p' .env | tail -n 1)"
echo "restore: this REPLACES the databases mcplain and umami of $DOMAIN with $FOLDER"
echo "restore: backup made on commit $(cat "$FOLDER/commit.txt"); this checkout is on $(git -c safe.directory="$ROOT" rev-parse HEAD)"
read -r -p "restore: type the domain ($DOMAIN) to confirm: " ANSWER
[ "$ANSWER" = "$DOMAIN" ] || fail "stopped: nothing was changed"

KEY="$(mktemp -p /dev/shm mcplain-age.XXXXXX)"
trap 'rm -f "$KEY"' EXIT
read -r -s -p "restore: paste the private age key (AGE-SECRET-KEY-...), then Enter: " LINE
echo
printf '%s\n' "$LINE" > "$KEY"
LINE=""
age --decrypt --identity "$KEY" --output /dev/null "$FOLDER/roles.sql.age" || fail "this key does not open the backup: nothing was changed"

SERVICES="$(docker compose config --services | grep -vx -e postgres -e migrate -e atelier)"
echo "restore: stopping $(echo $SERVICES)"
docker compose stop $SERVICES
docker compose up -d --wait postgres

echo "restore: roles (the errors 'already exists' are expected for the roles that are still there)"
age --decrypt --identity "$KEY" "$FOLDER/roles.sql.age" | docker compose exec -T postgres psql -U mcplain -d postgres -q || true
for DATABASE in mcplain umami; do
    echo "restore: database $DATABASE"
    docker compose exec -T postgres psql -U mcplain -d postgres -v ON_ERROR_STOP=1 -q \
        -c "DROP DATABASE IF EXISTS $DATABASE WITH (FORCE)"
    age --decrypt --identity "$KEY" "$FOLDER/$DATABASE.dump.age" \
        | docker compose exec -T postgres pg_restore -U mcplain -d postgres --create --exit-on-error
done

echo "restore: migrate gives the roles their passwords from .env again"
docker compose run --rm migrate
docker compose up -d --wait $SERVICES
echo "restore: done. Check the site, then run deploy/server/check-server.sh"
