#!/usr/bin/env bash
# Read-only checks of the server and of the stack: it changes nothing. Run it after the hardening, after each deploy and
# after each reboot (the automatic reboot of 04:30 included). One line per check, OK or FAIL; exit 1 if any FAIL.
# Usage: sudo deploy/server/check-server.sh. Guide: docs/deploy.fr.md. Claude never runs it.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FAILED=0

check() {
    local label="$1"
    shift
    if "$@" >/dev/null 2>&1; then
        echo "OK    $label"
    else
        echo "FAIL  $label"
        FAILED=1
    fi
}

[ "$(id -u)" = "0" ] || { echo "check-server: run it with sudo" >&2; exit 1; }
echo "check-server: $(. /etc/os-release && echo "$PRETTY_NAME"), up since $(uptime -s)"

check "clock synchronized by NTP (TOTP codes)" test "$(timedatectl show -p NTPSynchronized --value)" = "yes"
check "AppArmor active" grep -qx Y /sys/module/apparmor/parameters/enabled
check "Docker uses AppArmor" sh -c "docker info --format '{{json .SecurityOptions}}' | grep -q apparmor"
check "Docker uses seccomp" sh -c "docker info --format '{{json .SecurityOptions}}' | grep -q seccomp"
check "Docker starts at boot" systemctl is-enabled docker
check "SSH: root may not log in" sh -c "sshd -T | grep -qx 'permitrootlogin no'"
check "SSH: no password" sh -c "sshd -T | grep -qx 'passwordauthentication no'"
check "SSH: no keyboard-interactive" sh -c "sshd -T | grep -qx 'kbdinteractiveauthentication no'"
check "firewall active" sh -c "ufw status | grep -q '^Status: active'"
check "firewall opens SSH, 80 and 443 only" sh -c \
    "ufw status | grep -E 'ALLOW|LIMIT' | grep -vE '^(OpenSSH|22/tcp|80/tcp|443/tcp)( \(v6\))? ' | grep -q . && exit 1 || exit 0"
check "automatic security updates" sh -c "apt-config dump | grep -q 'APT::Periodic::Unattended-Upgrade \"1\"'"
check "automatic reboot at 04:30" sh -c "apt-config dump | grep -q 'Unattended-Upgrade::Automatic-Reboot-Time \"04:30\"'"
check "swap active" sh -c "swapon --noheadings | grep -q ."
check "backup timer active" systemctl is-active mcplain-backup.timer
check "a nightly backup less than 26 hours old" sh -c "find /var/backups/mcplain/daily -mindepth 1 -maxdepth 1 -mmin -1560 | grep -q ."

cd "$ROOT"
check "migrate ended well" test "$(docker compose ps -a --format '{{.ExitCode}}' migrate)" = "0"
for SERVICE in $(docker compose config --services | grep -vx -e migrate -e atelier); do
    STATE="$(docker compose ps --format '{{.State}} {{.Health}}' "$SERVICE" 2>/dev/null || true)"
    check "service $SERVICE running ($STATE)" sh -c "[ '$STATE' = 'running healthy' ] || [ '$STATE' = 'running ' ]"
done
PUBLISHED="$(docker compose ps --format '{{.Service}} {{.Ports}}' | grep -E '0\.0\.0\.0:|\[::\]:' | cut -d' ' -f1 | sort -u | tr '\n' ' ')"
check "only caddy publishes ports outside 127.0.0.1 ($PUBLISHED)" test "$PUBLISHED" = "caddy "

if [ "$FAILED" = "0" ]; then
    echo "check-server: all OK"
fi
exit "$FAILED"
