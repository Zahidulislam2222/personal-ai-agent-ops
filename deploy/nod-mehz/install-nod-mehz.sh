#!/bin/bash
# Install or update Nod (official self-host bundle) behind this server's Caddy. Run as root:
#   bash /srv/apps/nod-mehz/incoming/install-nod-mehz.sh
# Performs the same verification steps as Nod's own install.sh (checksums, revision, architecture,
# image identity), then starts the stack with compose.mehz.yaml (fixed networks + CPU caps), installs
# the Caddy site rendered from nod-mehz.caddy.template and the nightly backup.
# The public hostname comes from NOD_PUBLIC_URL in the private .env (never from this repository).
# Never runs `down -v`: the nod-mehz_* volumes hold all data.
set -euo pipefail
BASE=/srv/apps/nod-mehz
IN="$BASE/incoming"
SITE=/etc/caddy/sites.d/nod-mehz.caddy
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
cd "$IN"
PREV=""; RENDERED=""
cleanup() { [ -z "$PREV" ] || rm -f "$PREV"; [ -z "$RENDERED" ] || rm -f "$RENDERED"; }
trap cleanup EXIT

echo "== 1/8 verify uploaded files"
# MANIFEST.sha256 lists every repository file this installer reads, so a missing file stops here,
# before anything is changed. nod.env (private) and the bundle (official checksum) are checked separately.
sha256sum -c --quiet MANIFEST.sha256
[ -f nod.env ] || [ -f "$BASE/shared/.env" ] || { echo "missing nod.env and $BASE/shared/.env"; exit 1; }
shopt -s nullglob
bundles=(nod-server-linux-amd64-*.tar.gz)
shopt -u nullglob
[ "${#bundles[@]}" -eq 1 ] || { echo "expected exactly one bundle in $IN, found ${#bundles[@]}"; exit 1; }
BUNDLE=${bundles[0]}
sha256sum -c --quiet "$BUNDLE.sha256"            # official checksum from n8n's build
REV=$(basename "$BUNDLE" .tar.gz | sed 's/^nod-server-linux-amd64-//')
echo "bundle revision $REV"

echo "== 2/8 secrets (.env) — kept if already installed"
install -d -m 700 -o root -g root "$BASE/shared" "$BASE/backups" "$BASE/releases"
if [ ! -f "$BASE/shared/.env" ]; then install -m 600 -o root -g root nod.env "$BASE/shared/.env"; echo "installed .env"; else echo "kept existing .env"; fi
[ -f nod.env ] && { shred -u nod.env 2>/dev/null || rm -f nod.env; }
# Render the Caddy site now, before the running release is touched, so a bad NOD_PUBLIC_URL stops here.
RENDERED="$(mktemp)"
bash "$IN/render-caddy.sh" "$BASE/shared/.env" "$IN/nod-mehz.caddy.template" "$RENDERED"

echo "== 3/8 unpack release"
REL="$BASE/releases/$REV"
if [ ! -d "$REL" ]; then
  TMP=$(mktemp -d "$BASE/releases/.unpack.XXXX"); tar -xzf "$BUNDLE" -C "$TMP"
  mv "$TMP/nod-server-linux-amd64" "$REL"; rmdir "$TMP"
fi
chown -R root:root "$REL"; chmod 700 "$REL"
install -m 600 -o root -g root "$BASE/shared/.env" "$REL/.env"

echo "== 4/8 stop previous release (if any) — data volumes are kept"
if [ -L "$BASE/current" ] && [ "$(readlink -f "$BASE/current")" != "$REL" ]; then
  (cd "$BASE/current" && docker compose --file compose.yaml --env-file .env stop) || true
fi

# Nod's install.sh always runs `docker compose --file compose.yaml up`, which on this server fails
# ("all predefined address pools have been fully subnetted"). So this step performs the same checks
# as Nod's install.sh (bundle checksums, revision/architecture, setup.sh, image load + identity check)
# and then starts the stack with compose.mehz.yaml added (fixed 10.203.74.x/28 networks + CPU caps).
echo "== 5/8 verify bundle + load images (same checks as Nod's install.sh)"
cd "$REL"
install -m 644 -o root -g root "$IN/compose.mehz.yaml" "$REL/compose.mehz.yaml"
COMPOSE=(docker compose --file compose.yaml --file compose.mehz.yaml --env-file .env)
sha256sum -c --quiet checksums.sha256
revision=$(cat source-revision); architecture=$(cat architecture)
printf '%s' "$revision" | grep -Eq '^[a-f0-9]{40}$' || { echo "Invalid source revision"; exit 1; }
[ "$architecture" = amd64 ] || { echo "Unexpected bundle architecture $architecture"; exit 1; }
case "$(docker info --format '{{.OSType}}/{{.Architecture}}')" in linux/x86_64|linux/amd64) ;; *) echo "Docker is not linux/amd64"; exit 1 ;; esac
sh setup.sh >/dev/null
docker image load --input images.tar.gz >/dev/null
while read -r reference config target; do
  case "$reference" in nod-server:bundle-*|nod-browser:bundle-*|nod-workspace:bundle-*) ;; *) echo "Invalid bundled image reference"; exit 1 ;; esac
  actual=$(docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$reference")
  [ "$actual" = "$config linux/$architecture $revision" ] || [ "$actual" = "$target linux/$architecture $revision" ] || { echo "Loaded image does not match the bundle"; exit 1; }
done < images.txt
echo "  bundle + images verified (revision $revision)"

echo "== 6/8 start Nod (fixed networks 10.203.74.0/24, CPU caps)"
# Remove empty nod-mehz networks left by a failed earlier attempt (never touches volumes or other projects).
for net in $(docker network ls -q --filter label=com.docker.compose.project=nod-mehz); do
  [ "$(docker network inspect -f '{{len .Containers}}' "$net")" = 0 ] && docker network rm "$net" >/dev/null && echo "  removed empty network $net"
done
"${COMPOSE[@]}" config --quiet
"${COMPOSE[@]}" up -d --no-build --wait --wait-timeout 240
ln -sfn "$REL" "$BASE/current"
curl -sS -o /dev/null -w "  loopback HTTP %{http_code}\n" http://127.0.0.1:18123/ || true

echo "== 7/8 Caddy site"
if [ -f "$SITE" ]; then PREV="$(mktemp)"; cp "$SITE" "$PREV"; fi
restore_site() { if [ -n "$PREV" ]; then cp "$PREV" "$SITE"; else rm -f "$SITE"; fi; }
install -m 644 -o root -g root "$RENDERED" "$SITE"
if ! validate_out=$(caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1); then
  printf '%s\n' "$validate_out" | tail -n 20
  echo "caddy validate FAILED - restoring previous site"; restore_site; exit 1
fi
if ! systemctl reload caddy; then
  echo "caddy reload FAILED - restoring previous site"; restore_site; systemctl reload caddy || true; exit 1
fi

echo "== 8/8 nightly backup + first backup"
install -m 700 -o root -g root "$IN/backup-nod-mehz.sh" "$BASE/backup-nod-mehz.sh"
install -m 644 -o root -g root "$IN/nod-mehz-backup.cron" /etc/cron.d/nod-mehz-backup
"$BASE/backup-nod-mehz.sh"

"${COMPOSE[@]}" ps --format '{{.Service}} {{.Status}}'
echo "DONE: Nod $REV installed. Open $(grep -E '^NOD_PUBLIC_URL=' "$BASE/shared/.env" | tail -n 1 | cut -d= -f2-)"
