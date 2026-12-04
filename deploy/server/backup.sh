#!/usr/bin/env bash
# Encrypted backup of the two databases (mcplain and umami, with --create: owner and connect rights kept) and of the roles
# without their passwords. Encrypted with age for the public key of /etc/mcplain/backup-recipient.txt: the private key is
# never on this server. Kept: 7 nights in daily/, 4 Sundays in weekly/, the last 5 deploys in predeploy/.
# Usage, as root: deploy/server/backup.sh daily (the systemd timer) or predeploy (deploy.sh). Claude never runs it.
set -euo pipefail
umask 027

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BACKUPS="/var/backups/mcplain"
RECIPIENTS="/etc/mcplain/backup-recipient.txt"

fail() { echo "backup: $1" >&2; exit 1; }

MODE="${1:-}"
case "$MODE" in
    daily | predeploy) ;;
    *) fail "usage: deploy/server/backup.sh daily|predeploy" ;;
esac
[ "$(id -u)" = "0" ] || fail "run it as root (sudo)"
[ -d "$BACKUPS" ] || fail "$BACKUPS is missing: see docs/deploy.fr.md"
grep -q '^age1' "$RECIPIENTS" || fail "$RECIPIENTS must hold the public age key (age1...)"
if grep -q 'AGE-SECRET-KEY' "$RECIPIENTS"; then
    fail "$RECIPIENTS holds a PRIVATE key: remove it from this server"
fi

cd "$ROOT"
STAMP="$(date -u +%Y-%m-%dT%H%M%SZ)"
WORK="$(mktemp -d "$BACKUPS/.work.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

encrypt() { age --encrypt --recipients-file "$RECIPIENTS" --output "$1"; }
in_postgres() { docker compose exec -T postgres "$@"; }

echo "backup: $MODE $STAMP"
in_postgres pg_dump -U mcplain -d mcplain --create --format=custom | encrypt "$WORK/mcplain.dump.age"
in_postgres pg_dump -U mcplain -d umami --create --format=custom | encrypt "$WORK/umami.dump.age"
in_postgres pg_dumpall -U mcplain --roles-only --no-role-passwords | encrypt "$WORK/roles.sql.age"
git -c safe.directory="$ROOT" rev-parse HEAD > "$WORK/commit.txt"
(cd "$WORK" && sha256sum mcplain.dump.age umami.dump.age roles.sql.age commit.txt > SHA256SUMS)
chmod 0750 "$WORK"
mkdir -p "$BACKUPS/$MODE"
mv "$WORK" "$BACKUPS/$MODE/$STAMP"
trap - EXIT
echo "backup: written $BACKUPS/$MODE/$STAMP"

keep_last() {
    find "$1" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort | head -n "-$2" | while read -r OLD; do
        rm -rf "${1:?}/$OLD"
        echo "backup: removed the old $1/$OLD"
    done
}

if [ "$MODE" = "predeploy" ]; then
    keep_last "$BACKUPS/predeploy" 5
    exit 0
fi
if [ "$(date -u +%u)" = "7" ]; then
    mkdir -p "$BACKUPS/weekly"
    cp -a "$BACKUPS/daily/$STAMP" "$BACKUPS/weekly/$STAMP"
    echo "backup: Sunday, copied to $BACKUPS/weekly/$STAMP"
    keep_last "$BACKUPS/weekly" 4
fi
keep_last "$BACKUPS/daily" 7
