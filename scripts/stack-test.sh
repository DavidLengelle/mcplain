#!/usr/bin/env bash
# Stack tests on a throwaway stack. It builds the stack from this tree as the Docker project mcplain-stack (its own
# volume, images tagged :stack, website on 127.0.0.1:3410, Mailpit on 127.0.0.1:8425, random secrets, an empty Anthropic
# key), runs the Playwright tests of web/tests/e2e/stack, then destroys it with its volume, even when a test fails.
# Every docker compose command names the project, the two compose files and the throwaway env file, in a clean
# environment: neither .env nor a variable of the shell reaches the throwaway stack.
# The development stack (project mcplain) is only read: its containers, volumes, images and two row counts (read-only
# transaction) are compared before and after; the script fails if any of them is gone or changed.
# Usage, from web/: pnpm test:stack [Playwright arguments]. Guide: docs/web.fr.md.
set -euo pipefail

PROJECT="mcplain-stack"
DEV_PROJECT="mcplain"
WEB_PORT=3410
MAILPIT_PORT=8425
STACK_IMAGES="mcplain-api:stack mcplain-guichet:stack mcplain-web:stack mcplain-atelier:stack"
SECRETS="POSTGRES_PASSWORD BETTER_AUTH_SECRET MCPLAIN_ALTCHA_HMAC_KEY MCPLAIN_APP_DB_PASSWORD MCPLAIN_GUICHET_DB_PASSWORD MCPLAIN_FACTEUR_DB_PASSWORD MCPLAIN_UMAMI_DB_PASSWORD MCPLAIN_UMAMI_APP_SECRET MCPLAIN_UMAMI_TWO_FACTOR_KEY"
DEV_COUNTS="SELECT 'signup_counts', count(*) FROM signup_counts UNION ALL SELECT 'admin_actions', count(*) FROM admin_actions"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OVERLAY="$ROOT/web/tests/e2e/stack/compose.stack.yaml"
JOBS="$ROOT/var/jobs-stack"

fail() { echo "stack-test: $1" >&2; exit 1; }

for NAME in COMPOSE_PROJECT_NAME COMPOSE_FILE COMPOSE_ENV_FILES COMPOSE_PROFILES; do
    if [ -n "${!NAME+set}" ]; then
        fail "$NAME is set in this shell: run 'unset $NAME' first. Nothing was started nor destroyed."
    fi
done
command -v openssl >/dev/null 2>&1 || fail "openssl is missing"

WORK="$(mktemp -d)"
ENV_FILE="$WORK/stack.env"
BEFORE="$WORK/dev-before.txt"
AFTER="$WORK/dev-after.txt"
STATUS=1

stack_compose() {
    env -i PATH="$PATH" HOME="$HOME" ${DOCKER_HOST:+DOCKER_HOST="$DOCKER_HOST"} ${DOCKER_CONTEXT:+DOCKER_CONTEXT="$DOCKER_CONTEXT"} \
        ${DOCKER_CONFIG:+DOCKER_CONFIG="$DOCKER_CONFIG"} \
        docker compose -p "$PROJECT" -f "$ROOT/compose.yaml" -f "$OVERLAY" --env-file "$ENV_FILE" "$@"
}

dev_snapshot() {
    docker ps -a --no-trunc --filter "label=com.docker.compose.project=$DEV_PROJECT" --format 'container {{.ID}} {{.Names}} {{.Image}}'
    docker volume ls --filter "label=com.docker.compose.project=$DEV_PROJECT" --format 'volume {{.Name}}'
    docker image ls --no-trunc --format 'image {{.Repository}}:{{.Tag}} {{.ID}}' | awk '$2 !~ /:stack$/'
    local database
    database="$(docker ps -q --filter "label=com.docker.compose.project=$DEV_PROJECT" --filter "label=com.docker.compose.service=postgres")"
    if [ -n "$database" ]; then
        docker exec -e PGOPTIONS="-c default_transaction_read_only=on" "$database" \
            psql -U mcplain -d mcplain -At -F ' ' -c "$DEV_COUNTS" | sed 's/^/rows /'
    fi
}

target_is_the_throwaway_stack() {
    local name
    name="$(stack_compose config --format json | python3 -I -c 'import json, sys; print(json.load(sys.stdin)["name"])')"
    [ "$name" = "$PROJECT" ]
}

destroy() {
    if ! target_is_the_throwaway_stack; then
        echo "stack-test: the target project is not $PROJECT: nothing destroyed" >&2
        return 1
    fi
    stack_compose --profile '*' down --volumes --remove-orphans
    docker ps -aq --filter "label=mcplain.role=atelier" --filter "label=mcplain.dispatcher=stack" | xargs -r docker rm -f
    for IMAGE in $STACK_IMAGES; do
        if docker image inspect "$IMAGE" >/dev/null 2>&1; then
            docker image rm "$IMAGE"
        fi
    done
    rm -rf "$JOBS"
}

finish() {
    trap - EXIT INT TERM
    set +e
    echo "stack-test: destroying the throwaway stack $PROJECT"
    if ! destroy; then
        STATUS=1
    fi
    dev_snapshot | sort > "$AFTER"
    MISSING="$(comm -23 "$BEFORE" "$AFTER")"
    if [ -n "$MISSING" ]; then
        echo "stack-test: the development stack changed (lines gone or changed):" >&2
        echo "$MISSING" >&2
        STATUS=1
    else
        echo "stack-test: development stack unchanged ($(wc -l < "$BEFORE") lines compared)"
    fi
    rm -rf "$WORK"
    exit "$STATUS"
}

install -m 600 /dev/null "$ENV_FILE"
{
    for NAME in $SECRETS; do
        echo "$NAME=$(openssl rand -hex 32)"
    done
    echo "MCPLAIN_ANTHROPIC_API_KEY="
    echo "MCPLAIN_ALLOW_BENCH_ROLE=false"
    echo "MCPLAIN_WEB_PORT=$WEB_PORT"
    echo "MCPLAIN_MAILPIT_PORT=$MAILPIT_PORT"
    echo "MCPLAIN_JOBS_DIR=$JOBS"
    echo "MCPLAIN_DISPATCHER_ID=stack"
    echo "MCPLAIN_ATELIER_IMAGE=mcplain-atelier:stack"
    echo "MCPLAIN_UID=$(id -u)"
    echo "MCPLAIN_GID=$(id -g)"
    echo "DOCKER_GID=$(getent group docker | cut -d: -f3)"
} >> "$ENV_FILE"

dev_snapshot | sort > "$BEFORE"
trap finish EXIT INT TERM

echo "stack-test: removing what a previous run may have left"
destroy
install -d -m 755 "$JOBS"

echo "stack-test: building the images :stack"
stack_compose --profile '*' build
stack_compose up -d --wait umami
WEBSITE="$(stack_compose exec -T umami node -e '
const base = "http://127.0.0.1:3000";
(async () => {
  const login = await fetch(base + "/api/auth/login", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ username: "admin", password: "umami" }) });
  if (!login.ok) { console.error("login " + login.status); process.exit(1); }
  const { token } = await login.json();
  const website = await fetch(base + "/api/websites", { method: "POST", headers: { "content-type": "application/json", authorization: "Bearer " + token }, body: JSON.stringify({ name: "MCPlain stack test", domain: "localhost" }) });
  if (!website.ok) { console.error("website " + website.status); process.exit(1); }
  console.log((await website.json()).id);
})();
')"
[[ "$WEBSITE" =~ ^[0-9a-f-]{36}$ ]] || fail "the throwaway Umami gave no website id"
echo "MCPLAIN_UMAMI_WEBSITE_ID=$WEBSITE" >> "$ENV_FILE"

echo "stack-test: starting the throwaway stack $PROJECT (website http://127.0.0.1:$WEB_PORT, Mailpit http://127.0.0.1:$MAILPIT_PORT)"
stack_compose --profile dev up -d --wait
if ! stack_compose exec -T redacteur sh -c 'test -z "$MCPLAIN_ANTHROPIC_API_KEY"'; then
    fail "the writer of the throwaway stack has an Anthropic key: stopped before any test"
fi
echo "stack-test: the writer of the throwaway stack has an empty Anthropic key"

if (cd "$ROOT/web" && MCPLAIN_STACK_PROJECT="$PROJECT" MCPLAIN_STACK_ENV_FILE="$ENV_FILE" \
    pnpm exec playwright test --config playwright.stack.config.ts "$@"); then
    STATUS=0
else
    STATUS=$?
fi
