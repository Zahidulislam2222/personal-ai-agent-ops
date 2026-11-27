#!/bin/bash
# Render the Caddy site for Nod from nod-mehz.caddy.template.
# The public hostname is configuration, not code: it is read from NOD_PUBLIC_URL in the
# private .env file (the same value Nod itself requires), so no address lives in the repository.
# Usage: render-caddy.sh <env-file> <template> <output>
# Nothing is written to <output> unless the value is valid.
set -euo pipefail
[ $# -eq 3 ] || { echo "usage: $0 <env-file> <template> <output>" >&2; exit 2; }
ENV_FILE=$1
TEMPLATE=$2
OUT=$3
fail() { echo "render-caddy: $*" >&2; exit 1; }

[ -r "$ENV_FILE" ] || fail "cannot read $ENV_FILE"
[ -r "$TEMPLATE" ] || fail "cannot read $TEMPLATE"

# The last NOD_PUBLIC_URL line wins, as in Docker Compose. A missing line is an error, not a silent exit.
url=$(grep -E '^NOD_PUBLIC_URL=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- || true)
url=${url%$'\r'}
# Compose accepts one pair of surrounding quotes.
case $url in
  \"*\") url=${url#\"}; url=${url%\"} ;;
  \'*\') url=${url#\'}; url=${url%\'} ;;
esac
[ -n "$url" ] || fail "NOD_PUBLIC_URL is missing or empty in $ENV_FILE"
host=${url#https://}
[ "$host" != "$url" ] || fail "NOD_PUBLIC_URL must start with https://"

# A bare DNS hostname only: no port, path, trailing slash, IP address or other characters
# (Nod requires the exact origin). Hostnames are case-insensitive; the site uses lower case.
host=$(printf '%s' "$host" | tr '[:upper:]' '[:lower:]')
[ "${#host}" -le 253 ] || fail "hostname is longer than 253 characters"
printf '%s' "$host" | grep -Eq '^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])?$' \
  || fail "NOD_PUBLIC_URL must be https://<hostname> with nothing after the hostname"

sed "s/__NOD_HOSTNAME__/$host/g" "$TEMPLATE" > "$OUT"
if grep -q '__NOD_HOSTNAME__' "$OUT"; then rm -f "$OUT"; fail "placeholder left in $OUT"; fi
