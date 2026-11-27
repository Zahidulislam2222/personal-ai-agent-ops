#!/bin/bash
# Failover test for a self-hosted Nod: cut ONLY Nod's connection to ChatGPT (api.openai.com)
# in the middle of a task, so Nod must continue on its backup model (OpenRouter DeepSeek).
# Run as root on the VPS:
#   bash nod-chatgpt-cutoff.sh test     # arm: waits for Nod to talk to ChatGPT, cuts 25 s later, auto-restores after 5 min
#   bash nod-chatgpt-cutoff.sh on       # cut now (auto-restores after 5 min)
#   bash nod-chatgpt-cutoff.sh off      # restore now and print the packet and byte counters of the test rules
#   bash nod-chatgpt-cutoff.sh status
# Scope: only traffic FROM Nod's own Docker networks (10.203.74.0/24) TO api.openai.com.
# openrouter.ai (backup) stays reachable (it answered during the live test); no other app is touched.
# The address rule blocks every port on api.openai.com's addresses: if another OpenAI host such as the
# sign-in server shares those addresses, it is cut as well for the duration of the test.
# Rules are tagged "nod-failover-test", exist only in memory (a reboot also clears them).
set -euo pipefail
SRC=10.203.74.0/24
HOST=api.openai.com
TAG=nod-failover-test
CUT_DELAY=25       # seconds between the first ChatGPT traffic and the cut
CUT_MINUTES=5      # how long the cut lasts before the automatic restore
ARM_TIMEOUT=600    # stop waiting if Nod sends nothing to ChatGPT within this many seconds
TRIGGER_BYTES=20000

[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
iptables -nL DOCKER-USER >/dev/null 2>&1 || { echo "DOCKER-USER chain missing - Docker firewall not as expected"; exit 1; }

# Self-contained restore command (the timer runs this inline, never this file, so editing the file later
# changes nothing). It is single-quoted on purpose: the timer's shell expands it, not this script.
# It deletes at most 50 tagged rules and stops if a delete fails, so it can never loop forever.
# shellcheck disable=SC2016
RESTORE='i=0; while [ "$i" -lt 50 ] && n=$(iptables -L DOCKER-USER --line-numbers -n | awk "/nod-failover-test/ {print \$1; exit}") && [ -n "$n" ]; do iptables -D DOCKER-USER "$n" || break; i=$((i + 1)); done'
case $RESTORE in *"/$TAG/"*) ;; *) echo "RESTORE does not match TAG"; exit 1 ;; esac

ips() { getent ahostsv4 "$HOST" | awk '{print $1}' | sort -u; }
show() { iptables -L DOCKER-USER -v -x -n | awk -v t="$TAG" 'NR<=2 || $0 ~ t'; }
bytes() { iptables -L DOCKER-USER -v -x -n | awk -v t="$TAG-count" '$0 ~ t {s+=$2} END {print s+0}'; }
remove_all() { sh -c "$RESTORE"; systemctl stop "$TAG-restore-*.timer" 2>/dev/null || true; }
# Until the cut is fully in place, any exit or signal removes every test rule.
guard() {
  trap 'remove_all; echo "aborted - all test rules removed"; exit 1' HUP INT TERM
  trap 'remove_all' EXIT
}
unguard() { trap - EXIT HUP INT TERM; }

add_counters() {  # no target: only counts Nod -> ChatGPT traffic
  for ip in $(ips); do
    iptables -I DOCKER-USER -s "$SRC" -d "$ip" -p tcp --dport 443 -m comment --comment "$TAG-count"
  done
  iptables -I DOCKER-USER -s "$SRC" -p tcp --dport 443 -m string --string "$HOST" --algo bm -m comment --comment "$TAG-count"
}

cut() {
  # The restore timer is scheduled first, so a failure part-way through never leaves ChatGPT blocked.
  systemd-run --quiet --unit "$TAG-restore-$(date +%s)" --on-active="${CUT_MINUTES}m" /bin/sh -c "$RESTORE"
  # Established connections (by IP) and new connections (by TLS server name) both get a TCP reset.
  for ip in $(ips); do
    iptables -I DOCKER-USER -s "$SRC" -d "$ip" -p tcp -m comment --comment "$TAG-cut" -j REJECT --reject-with tcp-reset
  done
  iptables -I DOCKER-USER -s "$SRC" -p tcp --dport 443 -m string --string "$HOST" --algo bm -m comment --comment "$TAG-cut" -j REJECT --reject-with tcp-reset
  echo "$(date '+%H:%M:%S') ChatGPT CUT for Nod. Automatic restore in ${CUT_MINUTES} min (or run: bash $0 off)."
}

case "${1:-}" in
  test)
    remove_all; guard; add_counters
    start=$(bytes)
    echo "$(date '+%H:%M:%S') ARMED. Tell Claude 'armed' - the test task can be sent now (waiting up to $((ARM_TIMEOUT/60)) min)."
    seen=0
    for ((i = 0; i < ARM_TIMEOUT; i += 2)); do
      sleep 2
      now=$(bytes)
      if [ "$now" -gt $((start + TRIGGER_BYTES)) ]; then seen=1; break; fi
    done
    if [ "$seen" = 0 ]; then remove_all; echo "No ChatGPT traffic from Nod seen - nothing was cut."; exit 1; fi
    echo "$(date '+%H:%M:%S') Nod is working on ChatGPT ($((now - start)) bytes). Cutting in ${CUT_DELAY}s..."
    sleep "$CUT_DELAY"
    cut; unguard; show ;;
  on) remove_all; guard; add_counters; cut; unguard; show ;;
  off) echo "Final counters (pkts bytes) before restore:"; show; remove_all; echo "$(date '+%H:%M:%S') RESTORED - ChatGPT reachable again." ;;
  status) show; systemctl list-timers "$TAG-restore-*" --no-pager 2>/dev/null | head -5 ;;
  *) echo "usage: $0 test|on|off|status"; exit 1 ;;
esac
