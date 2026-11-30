#!/bin/bash
# Apply an updated compose.mehz.yaml to the running Nod release and recreate only the named services.
# Run as root (preferably inside tmux) after uploading all deploy/nod-mehz/ files to incoming/, for example:
#   bash /srv/apps/nod-mehz/incoming/apply-compose-override.sh browser
# Order: verify the upload; check the uploaded file merged with the release BEFORE touching anything; refuse
# when it also changes services that were not named; keep a dated copy of the live file; install it; recreate
# only the named services. If the restart fails or the script is interrupted, the previous file is put back
# and the services are restarted with it. Never runs `down` and never removes volumes: the nod-mehz_* volumes
# hold all data, including the browser profile.
set -euo pipefail
IN=$(cd "$(dirname "$0")" && pwd)
BASE=$(dirname "$IN")
WAIT=(--no-build --no-deps --wait --wait-timeout 240)  # same wait as install-nod-mehz.sh
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
[ "$#" -ge 1 ] || { echo "usage: $0 <service>... (for example: browser)"; exit 1; }
REL=$(readlink -f "$BASE/current")
if [ ! -f "$REL/compose.yaml" ] || [ ! -f "$REL/compose.mehz.yaml" ]; then echo "no running release at $BASE/current"; exit 1; fi
trap '' HUP  # a dropped SSH session must not stop the script halfway
sha() { sha256sum < "$1" | cut -d' ' -f1; }

echo "== 1/5 verify uploaded files"
(cd "$IN" && sha256sum -c --quiet MANIFEST.sha256)
cd "$REL"
COMPOSE=(docker compose --file compose.yaml --file compose.mehz.yaml --env-file .env)
UPLOADED=(docker compose --project-directory "$REL" --file "$REL/compose.yaml" --file "$IN/compose.mehz.yaml" --env-file "$REL/.env")

echo "== 2/5 check the uploaded file merged with this release (nothing is changed yet)"
"${UPLOADED[@]}" config --quiet || { echo "FAILED: the uploaded file does not merge with this release; nothing was changed"; exit 1; }
known=$("${UPLOADED[@]}" config --services)
for s in "$@"; do grep -qxF -- "$s" <<<"$known" || { echo "unknown service: $s"; exit 1; }; done
before=$("${COMPOSE[@]}" config --hash '*' | sort)
after=$("${UPLOADED[@]}" config --hash '*' | sort)
changed=$(comm -13 <(printf '%s\n' "$before") <(printf '%s\n' "$after") | cut -d' ' -f1)
for s in $changed; do
  printf '%s\n' "$@" | grep -qxF -- "$s" || { echo "the uploaded file also changes '$s': name it too; nothing was changed"; exit 1; }
done
"${UPLOADED[@]}" config "$@" | grep -E '^  [a-z][a-z-]*:$|mem_limit|memswap_limit|cpus:' || true

echo "== 3/5 keep a copy of the live file, then install the uploaded one"
SAVED="$BASE/shared/compose.mehz.yaml.$(date -u +%Y%m%dT%H%M%SZ)"
(umask 077 && cp "$REL/compose.mehz.yaml" "$SAVED")
echo "  live before: $(sha "$REL/compose.mehz.yaml") (copy: $SAVED)"
echo "  uploaded:    $(sha "$IN/compose.mehz.yaml")"
rollback() {  # put the previous file back and restart the named services with it; never exits by itself
  trap - INT TERM
  if cp "$SAVED" "$REL/compose.mehz.yaml"; then
    echo "  previous file put back: $(sha "$REL/compose.mehz.yaml")"
    "${COMPOSE[@]}" up -d "${WAIT[@]}" "$@" || echo "  restart with the previous file failed too: check 'docker compose ps'"
  else
    echo "  COULD NOT put the previous file back; it is at $SAVED"
  fi
}
trap 'echo "interrupted"; rollback "$@"; exit 1' INT TERM
cp "$IN/compose.mehz.yaml" "$REL/compose.mehz.yaml"

echo "== 4/5 recreate only: $*"
if ! "${COMPOSE[@]}" up -d "${WAIT[@]}" "$@"; then
  echo "FAILED: restart with the new file"; rollback "$@"; exit 1
fi
trap - INT TERM

echo "== 5/5 result"
echo "  live after:  $(sha "$REL/compose.mehz.yaml")"
for s in "$@"; do
  docker inspect -f "  $s: {{.State.Status}}, memory limit {{.HostConfig.Memory}} bytes, CPUs {{.HostConfig.NanoCpus}} (billionths)" \
    "$("${COMPOSE[@]}" ps -q "$s")" || echo "  $s: could not read the container; check 'docker compose ps'"
done
echo "DONE. To undo: cp $SAVED $REL/compose.mehz.yaml, then in $REL run:"
echo "  docker compose --file compose.yaml --file compose.mehz.yaml --env-file .env up -d ${WAIT[*]} $*"
