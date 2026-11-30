#!/bin/bash
# Automated checks for deploy/nod-mehz/apply-compose-override.sh (runs in CI and locally:
# bash tests/apply-compose-override.test.sh). `docker` and `id` are replaced by stubs on PATH, so no
# container, root or server is needed; the docker stub logs every call (with the live file's SHA-256 at
# each restart) and can be told to fail.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SCRIPT="$ROOT/deploy/nod-mehz/apply-compose-override.sh"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
pass=0; fail=0
check() {  # check <description> <command...>: passes when the command succeeds
  local name=$1; shift
  if "$@"; then echo "PASS $name"; pass=$((pass + 1)); else echo "FAIL $name"; fail=$((fail + 1)); fi
}

mkdir -p "$WORK/bin"
cat > "$WORK/bin/id" <<'EOF'
#!/bin/bash
echo "${STUB_UID:-0}"
EOF
cat > "$WORK/bin/docker" <<'EOF'
#!/bin/bash
# "uploaded" calls name incoming/compose.mehz.yaml; the others use the live file in the release.
echo "$*" >> "$STUB_LOG"
args=" $* "
uploaded=; case "$args" in *"/incoming/compose.mehz.yaml "*) uploaded=1 ;; esac
case "$args" in
  *" config --services "*) printf 'server\nbrowser\nworkspace\n' ;;
  *" config --hash "*)
    printf 'server s1\nworkspace w1\n'
    if [ -n "$uploaded" ]; then echo "browser b2"; else echo "browser b1"; fi
    [ -z "$uploaded" ] || [ -z "${STUB_ALSO_CHANGES:-}" ] || echo "server s2" ;;
  *" config --quiet "*) [ -z "$uploaded" ] || [ -z "${STUB_CONFIG_FAIL:-}" ] || { echo "invalid compose project" >&2; exit 1; } ;;
  *" config "*) printf 'services:\n  browser:\n    cpus: 2.0\n    mem_limit: "4294967296"\n' ;;
  *" up -d "*)
    echo "UP live=$(sha256sum < compose.mehz.yaml | cut -d' ' -f1)" >> "$STUB_LOG"
    n=$(grep -c '^UP ' "$STUB_LOG")
    [ -n "${STUB_INTERRUPT:-}" ] && [ "$n" = 1 ] && { kill -TERM "$PPID"; sleep 1; exit 1; }
    [ -z "${STUB_UP_FAIL:-}" ] || [ "$n" -gt "${STUB_UP_FAIL}" ] || { echo "container unhealthy" >&2; exit 1; } ;;
  *" ps -q "*) [ -n "${STUB_PS_EMPTY:-}" ] || echo "c0ffee" ;;
  *"inspect "*) [ -z "${STUB_PS_EMPTY:-}" ] || exit 1; echo "  browser: running, memory limit 4294967296 bytes" ;;
esac
EOF
chmod +x "$WORK/bin/id" "$WORK/bin/docker"

setup() {  # a fake /srv/apps/nod-mehz with a running release (old file) and an upload (new file)
  local b="$WORK/case"
  rm -rf "$b"; mkdir -p "$b/incoming" "$b/releases/r1" "$b/shared"
  printf 'services:\n  browser:\n    cpus: 2\n' > "$b/releases/r1/compose.mehz.yaml"
  printf 'services: {}\n' > "$b/releases/r1/compose.yaml"
  : > "$b/releases/r1/.env"
  ln -s "$b/releases/r1" "$b/current"
  cp "$SCRIPT" "$b/incoming/"
  printf 'services:\n  browser:\n    cpus: 2\n    mem_limit: 4g\n' > "$b/incoming/compose.mehz.yaml"
  (cd "$b/incoming" && sha256sum apply-compose-override.sh compose.mehz.yaml > MANIFEST.sha256)
  : > "$WORK/log"
  OLD=$(sha256sum < "$b/releases/r1/compose.mehz.yaml" | cut -d' ' -f1)
  NEW=$(sha256sum < "$b/incoming/compose.mehz.yaml" | cut -d' ' -f1)
  CASE=$b
}
run() { PATH="$WORK/bin:$PATH" STUB_LOG="$WORK/log" bash "$CASE/incoming/apply-compose-override.sh" "$@" > "$WORK/out" 2>&1; }
live_is() { [ "$(sha256sum < "$CASE/current/compose.mehz.yaml" | cut -d' ' -f1)" = "$1" ]; }
said() { grep -q -- "$1" "$WORK/out"; }
ups() { grep -c '^UP ' "$WORK/log"; }
no_up() { [ "$(ups)" = 0 ]; }
restarts_saw() { [ "$(grep '^UP ' "$WORK/log" | cut -d= -f2 | tr '\n' ' ')" = "$* " ]; }
saved_copy() { find "$CASE/shared" -name 'compose.mehz.yaml.*' | head -n 1; }
saved_old() { local f; f=$(saved_copy); [ -n "$f" ] && [ "$(sha256sum < "$f" | cut -d' ' -f1)" = "$OLD" ]; }
saved_private() { [ "$(uname -s)" != Linux ] || [ "$(stat -c %a "$(saved_copy)")" = 600 ]; }  # Windows has no modes
never_down() { ! grep -qE " down| -v( |$)|volume" "$WORK/log"; }
untouched() { live_is "$OLD" && no_up && [ -z "$(saved_copy)" ]; }
only_browser_restarted() { [ "$(grep -c ' up -d --no-build --no-deps --wait --wait-timeout 240 browser$' "$WORK/log")" = "$(ups)" ]; }

# 1. Success: new file live, old one kept privately, only the named service recreated; hashes and undo shown.
setup
check "success exits 0" run browser
check "live file is the uploaded one" live_is "$NEW"
check "previous file kept in shared/" saved_old
check "kept copy readable by its owner only" saved_private
check "one restart, made with the new file" restarts_saw "$NEW"
check "restart names only browser, no deps, no build" only_browser_restarted
check "never down or volume removal" never_down
check "prints the live hash before" said "live before: $OLD"
check "prints the uploaded hash" said "uploaded:    $NEW"
check "prints the live hash after" said "live after:  $NEW"
check "prints how to undo" said "To undo: cp "
check "finished" said "DONE"

# 2. Refusals before anything changes.
setup
check "not root refused" eval '! STUB_UID=1000 run browser'
check "not root: nothing changed" untouched
setup
check "no service refused" eval '! run'
check "no service: usage shown" said "usage:"
check "no service: nothing changed" untouched
setup
check "unknown service refused" eval '! run brwoser'
check "unknown service named" said "unknown service: brwoser"
check "unknown service: nothing changed" untouched
setup
printf '# changed after the manifest\n' >> "$CASE/incoming/compose.mehz.yaml"
check "upload not matching its manifest refused" eval '! run browser'
check "manifest failure: nothing changed" untouched
setup
check "uploaded file that does not merge refused" eval '! STUB_CONFIG_FAIL=1 run browser'
check "merge failure: nothing changed" untouched
check "merge failure: says nothing was changed" said "nothing was changed"
setup
check "upload changing an unnamed service refused" eval '! STUB_ALSO_CHANGES=1 run browser'
check "names the unnamed service" said "also changes 'server'"
check "unnamed change: nothing changed" untouched
setup
check "naming both services is accepted" eval 'STUB_ALSO_CHANGES=1 run browser server'

# 3. Restart fails: previous file back, then the service restarted with it (in that order).
setup
check "failed restart fails" eval '! STUB_UP_FAIL=1 run browser'
check "failed restart: previous file back" live_is "$OLD"
check "failed restart: new file first, then restarted with the previous file" restarts_saw "$NEW" "$OLD"
check "failed restart: prints the restored hash" said "previous file put back: $OLD"

# 4. Interrupted during the restart: same rollback.
setup
check "interrupted run fails" eval '! STUB_INTERRUPT=1 run browser'
check "interrupted: previous file back" live_is "$OLD"
check "interrupted: restarted with the previous file" restarts_saw "$NEW" "$OLD"

# 5. Container cannot be read afterwards: the change stands and the result is still printed.
setup
check "unreadable container still succeeds" eval 'STUB_PS_EMPTY=1 run browser'
shows_result() { said "live after:  $NEW" && said "To undo"; }
check "unreadable container: live hash and undo printed" shows_result
check "unreadable container: says so" said "could not read the container"

echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ]
