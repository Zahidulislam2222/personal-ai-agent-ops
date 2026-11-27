#!/bin/bash
# Automated checks for deploy/nod-mehz/render-caddy.sh (runs in CI and locally: bash tests/render-caddy.test.sh).
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
RENDER="$ROOT/deploy/nod-mehz/render-caddy.sh"
TEMPLATE="$ROOT/deploy/nod-mehz/nod-mehz.caddy.template"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
pass=0; fail=0
check() {  # check <description> <command...>: passes when the command succeeds
  local name=$1; shift
  if "$@"; then echo "PASS $name"; pass=$((pass + 1)); else echo "FAIL $name"; fail=$((fail + 1)); fi
}
env_with() { printf 'COMPOSE_PROJECT_NAME=nod-mehz\nNOD_PUBLIC_URL=%s\n' "$1" > "$WORK/env"; }
render() { rm -f "$WORK/out"; bash "$RENDER" "$WORK/env" "$TEMPLATE" "$WORK/out" 2> "$WORK/err"; }
site_is() { grep -qx "$1 {" "$WORK/out" && ! grep -q '__NOD_HOSTNAME__' "$WORK/out"; }
only_placeholder_changed() { diff <(sed "s/$1/__NOD_HOSTNAME__/g" "$WORK/out") "$TEMPLATE" >/dev/null; }
rejected() { ! render && [ ! -e "$WORK/out" ] && [ -s "$WORK/err" ]; }
err_says() { grep -q "$1" "$WORK/err"; }

# 1. A valid hostname is substituted everywhere and nothing else changes.
env_with "https://agent.example.org"
check "valid hostname renders" render
check "site address is the hostname" site_is 'agent\.example\.org'
check "only the placeholder changed" only_placeholder_changed 'agent\.example\.org'

# 2. Accepted variations.
printf 'NOD_PUBLIC_URL=https://agent.example.org\r\n' > "$WORK/env"
check "CRLF env file handled" eval 'render && site_is "agent\.example\.org"'
env_with "https://Agent.Example.ORG"
check "upper case is lowered" eval 'render && site_is "agent\.example\.org"'
env_with '"https://agent.example.org"'
check "double-quoted value accepted" eval 'render && site_is "agent\.example\.org"'
env_with "'https://agent.example.org'"
check "single-quoted value accepted" eval 'render && site_is "agent\.example\.org"'
printf 'NOD_PUBLIC_URL=https://old.example.org\nNOD_PUBLIC_URL=https://new.example.org\n' > "$WORK/env"
check "last NOD_PUBLIC_URL wins" eval 'render && site_is "new\.example\.org"'

# 3. Unsafe or malformed values are rejected, with a message and no output file.
long="$(printf 'a%.0s' {1..63}).$(printf 'b%.0s' {1..63}).$(printf 'c%.0s' {1..63}).$(printf 'd%.0s' {1..62}).org"
for value in "" "http://agent.example.org" "https://agent.example.org/" "https://agent.example.org:8443" \
             "https://agent example.org" "https://agent.example.org;rm -rf /" "https://localhost" \
             "https://a/b.example.org" "https://1.2.3.4" "https://agent&.example.org" 'https://agent\.example.org' \
             "https://agent.example.org{" "https://agent.example.org}" '"https://agent.example.org' \
             "https://-agent.example.org" "https://agent.example.org." "https://$long"; do
  env_with "$value"
  check "rejects '${value:0:48}'" rejected
done

# 4. Missing NOD_PUBLIC_URL is rejected with a clear message.
printf 'COMPOSE_PROJECT_NAME=nod-mehz\n' > "$WORK/env"
check "missing NOD_PUBLIC_URL rejected" rejected
check "missing NOD_PUBLIC_URL explained" err_says 'missing or empty'

# 5. Missing env file and wrong argument count.
rm -f "$WORK/env"
check "missing env file rejected" rejected
usage_exit() { bash "$RENDER" 2>/dev/null; [ $? -eq 2 ]; }
check "usage error on wrong arguments" usage_exit

echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
