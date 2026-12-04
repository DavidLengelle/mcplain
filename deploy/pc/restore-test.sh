#!/usr/bin/env bash
# Restore test, on the PC only: opens one backup folder in a throwaway PostgreSQL (same pinned image, no network), then
# checks it: the Alembic version of the commit of the backup, the tables, the connect rights between the two databases,
# the roles back without password, and it prints the number of rows of the main tables. It removes everything at the end.
# Usage: deploy/pc/restore-test.sh <backup folder> [private age key, ~/.config/mcplain/backup-identity.txt by default]
# Guide: docs/deploy.fr.md. Claude never runs it.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FOLDER="${1:-}"
IDENTITY="${2:-$HOME/.config/mcplain/backup-identity.txt}"
NAME="mcplain-restore-test-$$"
FAILED=0

fail() { echo "restore-test: $1" >&2; exit 1; }
check() {
    if [ "$2" = "$3" ]; then
        echo "OK    $1"
    else
        echo "FAIL  $1 (expected $3, got $2)"
        FAILED=1
    fi
}

[ -n "$FOLDER" ] || fail "usage: deploy/pc/restore-test.sh <backup folder> [private age key]"
[ -f "$IDENTITY" ] || fail "$IDENTITY is missing"
(cd "$FOLDER" && sha256sum --check --quiet SHA256SUMS) || fail "the backup is damaged (SHA256SUMS)"
COMMIT="$(cat "$FOLDER/commit.txt")"
git -C "$ROOT" cat-file -e "$COMMIT^{commit}" 2>/dev/null || fail "commit $COMMIT unknown here: run git fetch first"
EXPECTED="$(git -C "$ROOT" ls-tree --name-only "$COMMIT" api/migrations/versions/ | grep '\.py$' \
    | while read -r FILE; do git -C "$ROOT" show "$COMMIT:$FILE"; done | python3 -I -c '
import re, sys
text = sys.stdin.read()
revisions = set(re.findall(r"^revision[^=]*= \"([^\"]+)\"", text, re.MULTILINE))
parents = set(re.findall(r"^down_revision[^=]*= \"([^\"]+)\"", text, re.MULTILINE))
print(" ".join(sorted(revisions - parents)))
')"
IMAGE="$(sed -n 's/^    image: \(postgres:.*\)$/\1/p' "$ROOT/compose.yaml" | head -n 1)"
[ -n "$IMAGE" ] || fail "no PostgreSQL image found in compose.yaml"

echo "restore-test: backup of commit $COMMIT, expected Alembic version $EXPECTED, image $IMAGE"
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT
docker run -d --rm --name "$NAME" --network none -e POSTGRES_USER=mcplain -e POSTGRES_DB=postgres \
    -e POSTGRES_PASSWORD="$(openssl rand -hex 16)" "$IMAGE" >/dev/null
for _ in $(seq 1 60); do
    if docker exec "$NAME" pg_isready -U mcplain -d postgres -q; then
        break
    fi
    sleep 1
done
docker exec "$NAME" pg_isready -U mcplain -d postgres -q || fail "the throwaway PostgreSQL does not start"

age --decrypt --identity "$IDENTITY" "$FOLDER/roles.sql.age" | docker exec -i "$NAME" psql -U mcplain -d postgres -q 2>/dev/null || true
for DATABASE in mcplain umami; do
    age --decrypt --identity "$IDENTITY" "$FOLDER/$DATABASE.dump.age" \
        | docker exec -i "$NAME" pg_restore -U mcplain -d postgres --create --exit-on-error \
        || fail "pg_restore of $DATABASE failed"
done

sql() { docker exec "$NAME" psql -U mcplain -d "$1" -At -v ON_ERROR_STOP=1 -c "$2"; }
check "Alembic version" "$(sql mcplain 'SELECT version_num FROM alembic_version')" "$EXPECTED"
check "umami may not connect to mcplain" "$(sql postgres "SELECT has_database_privilege('umami', 'mcplain', 'CONNECT')")" "f"
check "mcplain_app may connect to mcplain" "$(sql postgres "SELECT has_database_privilege('mcplain_app', 'mcplain', 'CONNECT')")" "t"
check "mcplain_guichet may not connect to umami" "$(sql postgres "SELECT has_database_privilege('mcplain_guichet', 'umami', 'CONNECT')")" "f"
check "the schema auth belongs to mcplain_guichet" "$(sql mcplain "SELECT nspowner::regrole FROM pg_namespace WHERE nspname = 'auth'")" "mcplain_guichet"
ROLES="SELECT count(*) FROM pg_authid WHERE rolname IN ('mcplain_app', 'mcplain_guichet', 'mcplain_facteur', 'umami') AND rolpassword IS NULL"
check "four service roles, back without password (migrate gives it)" "$(sql postgres "$ROLES")" "4"

echo "restore-test: rows of the main tables"
for TABLE in analyses ai_texts ai_calls reports mail_outbox admin_actions 'auth."user"' 'auth."session"' 'auth."twoFactor"'; do
    echo "      mcplain $TABLE: $(sql mcplain "SELECT count(*) FROM $TABLE")"
done
for TABLE in website session website_event; do
    echo "      umami $TABLE: $(sql umami "SELECT count(*) FROM $TABLE")"
done

if [ "$FAILED" = "0" ]; then
    echo "restore-test: all OK, the throwaway PostgreSQL is removed"
fi
exit "$FAILED"
