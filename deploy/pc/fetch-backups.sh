#!/usr/bin/env bash
# Copies the encrypted backups of one server to this PC, once a week, by SSH; files already here are never replaced.
# Usage: deploy/pc/fetch-backups.sh mcplain-prod|mcplain-essai [target folder, ~/mcplain-backups/<host> by default]
# Guide: docs/deploy.fr.md. Claude never runs it.
set -euo pipefail

HOST="${1:-}"
case "$HOST" in
    mcplain-prod | mcplain-essai) ;;
    *) echo "usage: deploy/pc/fetch-backups.sh mcplain-prod|mcplain-essai [target folder]" >&2; exit 1 ;;
esac
TARGET="${2:-$HOME/mcplain-backups/$HOST}"
mkdir -p "$TARGET"
chmod 700 "$TARGET"
echo "fetch-backups: $HOST:/var/backups/mcplain/ to $TARGET (nothing is deleted, nothing already here is replaced)"
rsync --archive --ignore-existing --exclude '.work.*' "$HOST:/var/backups/mcplain/" "$TARGET/"
echo "fetch-backups: done; newest backups:"
find "$TARGET" -mindepth 2 -maxdepth 2 -type d | sort | tail -n 3
