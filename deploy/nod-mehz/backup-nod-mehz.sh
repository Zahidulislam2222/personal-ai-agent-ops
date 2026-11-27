#!/bin/bash
# Nightly Nod backup using the official deployment/self-host/backup.sh. Keeps the newest 14.
set -euo pipefail
BASE=/srv/apps/nod-mehz
DEST="$BASE/backups"
KEEP=14
install -d -m 700 "$DEST"
cd "$BASE/current"
sh backup.sh "$DEST/$(date -u +%Y%m%dT%H%M%SZ)"
chmod -R go-rwx "$DEST"
# Backup folders are named by UTC timestamp, so a reverse name sort is newest first.
find "$DEST" -mindepth 1 -maxdepth 1 -type d -name '2*Z' | sort -r | tail -n +$((KEEP + 1)) | while IFS= read -r old; do
  rm -rf -- "$old"
done
echo "$(date -u +%FT%TZ) nod backup ok"
