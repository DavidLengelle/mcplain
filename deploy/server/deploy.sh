#!/usr/bin/env bash
# Deploys one commit of the public repository on this server: checks, backup, checkout, build, migrations, restart, health.
# Usage, from anywhere, as the admin user (group docker; sudo is asked for the backup only):
#   deploy/server/deploy.sh <full sha of a commit of main whose CI is green>
# Rollback: run it again with the previous commit, plus deploy/server/restore.sh if a migration demands it.
# Guide: docs/deploy.fr.md. Claude never runs this script.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ENV_FILE="$ROOT/.env"
CHECK_RUNS="https://api.github.com/repos/DavidLengelle/mcplain/commits"
REQUIRED_CHECKS="engine api web auth postgres-roles atelier-image"
OVERLAY="compose.yaml:deploy/compose.prod.yaml"
LOG_FILE="$HOME/mcplain-deploys.log"

say() { echo "deploy: $1"; }
fail() { echo "deploy: $1" >&2; exit 1; }
env_value() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1; }

SHA="${1:-}"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || fail "usage: deploy/server/deploy.sh <full commit sha, 40 characters>"
cd "$ROOT"

say "1/7 checks of the server and of .env"
[ -f "$ENV_FILE" ] || fail ".env is missing: see docs/deploy.fr.md"
[ "$(stat -c %a "$ENV_FILE")" = "600" ] || fail ".env must have the rights 600 (chmod 600 .env)"
[ "$(env_value COMPOSE_FILE)" = "$OVERLAY" ] || fail "COMPOSE_FILE must be $OVERLAY in .env"
DOMAIN="$(env_value MCPLAIN_DOMAIN)"
[ -n "$DOMAIN" ] || fail "MCPLAIN_DOMAIN is empty in .env"
[ "$(env_value MCPLAIN_ALLOW_BENCH_ROLE)" = "false" ] || fail "MCPLAIN_ALLOW_BENCH_ROLE must be false on a server"
if [[ "$DOMAIN" == essai.* ]] && [ -n "$(env_value MCPLAIN_ANTHROPIC_API_KEY)" ]; then
    fail "rehearsal: MCPLAIN_ANTHROPIC_API_KEY must stay empty"
fi
if [[ ",$(env_value COMPOSE_PROFILES)," == *",smtp,"* ]]; then
    [ "$(env_value MCPLAIN_SMTP_HOST)" = "smtp.tem.scaleway.com" ] || fail "MCPLAIN_SMTP_HOST must be smtp.tem.scaleway.com"
    [ "$(env_value MCPLAIN_SMTP_PORT)" = "587" ] || fail "MCPLAIN_SMTP_PORT must be 587"
    [ "$(env_value MCPLAIN_SMTP_STARTTLS)" = "true" ] || fail "MCPLAIN_SMTP_STARTTLS must be true"
    [ -n "$(env_value MCPLAIN_SMTP_USER)" ] && [ -n "$(env_value MCPLAIN_SMTP_PASSWORD)" ] || fail "the SMTP account is empty"
fi
[ "$(timedatectl show -p NTPSynchronized --value)" = "yes" ] || fail "the clock is not synchronized (NTP): TOTP codes would fail"
[ "$(cat /sys/module/apparmor/parameters/enabled 2>/dev/null)" = "Y" ] || fail "AppArmor is not active"
docker info --format '{{json .SecurityOptions}}' | grep -q apparmor || fail "Docker does not use AppArmor"
[ -z "$(git status --porcelain)" ] || fail "the checkout has local changes: nothing was changed"

say "2/7 the commit and its CI"
git fetch --quiet origin main
git cat-file -e "$SHA^{commit}" 2>/dev/null || fail "unknown commit $SHA"
git merge-base --is-ancestor "$SHA" origin/main || fail "$SHA is not on main"
curl -fsS --max-time 30 -H "Accept: application/vnd.github+json" "$CHECK_RUNS/$SHA/check-runs?per_page=100" \
    | REQUIRED="$REQUIRED_CHECKS" python3 -I -c '
import json, os, sys
seen = {}
for run in json.load(sys.stdin)["check_runs"]:
    seen.setdefault(run["name"], []).append(run["conclusion"])
missing = [name for name in os.environ["REQUIRED"].split() if name not in seen]
red = sorted(name for name, results in seen.items() if any(result not in ("success", "skipped", "neutral") for result in results))
if missing or red:
    print("CI not green: missing " + ", ".join(missing) + "; not successful " + ", ".join(red), file=sys.stderr)
    sys.exit(1)
' || fail "the CI of $SHA is not green: nothing was changed"

CURRENT="$(git rev-parse HEAD)"
say "now: $CURRENT"
say "next: $SHA $(git log -1 --format=%s "$SHA")"
if [ -n "$(git diff --name-only "$CURRENT" "$SHA" -- api/migrations/versions)" ]; then
    say "WARNING: this commit changes the migrations; going back to $CURRENT will need a restore."
fi
say "steps: backup in predeploy/, checkout, build, start (migrate runs first), health check on https://$DOMAIN"
read -r -p "deploy: type yes to go on: " ANSWER
[ "$ANSWER" = "yes" ] || fail "stopped: nothing was changed"

say "3/7 backup before the deploy"
if [ -n "$(docker compose ps -q postgres 2>/dev/null)" ]; then
    sudo "$ROOT/deploy/server/backup.sh" predeploy
else
    say "no database yet (first deploy): no backup"
fi

say "4/7 checkout $SHA"
git -c advice.detachedHead=false checkout --quiet --detach "$SHA"

say "5/7 build"
docker compose pull --quiet --ignore-buildable
docker compose --profile atelier build atelier
docker compose build

say "6/7 start"
SERVICES="$(docker compose config --services | grep -vx -e migrate -e atelier)"
docker compose up -d --wait --remove-orphans $SERVICES
[ "$(docker compose ps -a --format '{{.ExitCode}}' migrate)" = "0" ] || fail "migrate did not end well: docker compose logs migrate"

say "7/7 health"
CURL=(curl -fsS --max-time 20 --resolve "$DOMAIN:443:127.0.0.1" --resolve "$DOMAIN:80:127.0.0.1")
if [[ "$(env_value MCPLAIN_ACME_CA)" == *staging* ]]; then
    CURL+=(--insecure)
fi
"${CURL[@]}" -o /dev/null "https://$DOMAIN/api/health" || fail "https://$DOMAIN/api/health does not answer"
"${CURL[@]}" -o /dev/null "https://$DOMAIN/" || fail "https://$DOMAIN/ does not answer"
[ "$("${CURL[@]}" -o /dev/null -w '%{http_code}' "http://$DOMAIN/" || true)" = "308" ] || fail "http:// does not lead to https://"
[ "$("${CURL[@]}" -o /dev/null -w '%{http_code}' -X POST "https://$DOMAIN/umami/api/websites" || true)" = "404" ] \
    || fail "the website lets the API of Umami through"
PUBLISHED="$(docker compose ps --format '{{.Service}} {{.Ports}}' | grep -E '0\.0\.0\.0:|\[::\]:' | cut -d' ' -f1 | sort -u | tr '\n' ' ')"
[ "$PUBLISHED" = "caddy " ] || fail "services published outside 127.0.0.1: $PUBLISHED"
[ "$(docker inspect -f '{{.AppArmorProfile}}' "$(docker compose ps -q api)")" = "docker-default" ] || fail "the API runs without AppArmor"
SQL="SELECT count(*) FROM auth.\"user\" WHERE role = 'bench'"
[ "$(docker compose exec -T postgres psql -U mcplain -d mcplain -At -c "$SQL")" = "0" ] || fail "a bench account exists"
SQL="SELECT rolcreatedb FROM pg_roles WHERE rolname = 'mcplain_app'"
[ "$(docker compose exec -T postgres psql -U mcplain -d mcplain -At -c "$SQL")" = "f" ] || fail "mcplain_app may create databases"

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $SHA $DOMAIN" >> "$LOG_FILE"
say "done: $SHA runs on https://$DOMAIN (journal: $LOG_FILE)"
