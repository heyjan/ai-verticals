#!/usr/bin/env bash
# Daily gzipped pg_dump of the ai-verticals DB. Keeps the newest $KEEP backups.
# Old backups are only deleted after a new dump has succeeded and passed `gzip -t`.
set -euo pipefail
umask 077
export DOCKER_HOST="${DOCKER_HOST:-unix:///run/user/1000/docker.sock}"
DIR="$HOME/backups/ai-verticals"
KEEP=2
STAMP="$(TZ=Europe/Berlin date +%F_%H%M)"
OUT="$DIR/ai-verticals-$STAMP.sql.gz"
TMP="$OUT.partial"

mkdir -p "$DIR"
cd "$HOME/ai-verticals"
trap 'rm -f "$TMP"' EXIT

docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --clean --if-exists' | gzip -9 > "$TMP"
gzip -t "$TMP"
[ "$(gzip -dc "$TMP" | head -c 1000 | wc -c)" -ge 1000 ] || { echo "dump suspiciously small, keeping old backups" >&2; exit 1; }
mv "$TMP" "$OUT"

ls -1t "$DIR"/ai-verticals-*.sql.gz | tail -n +$((KEEP+1)) | xargs -r rm -f --
echo "$(date -Is) backup ok: $OUT ($(du -h "$OUT" | cut -f1))"
ls -lh "$DIR"
