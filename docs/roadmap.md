# Roadmap

Everything on this page is **planned, not built**. Items are ordered; each has a check that marks it done.

## Next (operations hardening)

| # | Item | Done when |
|---|---|---|
| 1 | Restore drill into a fresh project with its own subnets | Restored agent answers, memory and schedules present; time measured against the 4 h target |
| 2 | Encrypted off-server backup copy (for example `age` or `restic` to object storage) | A copy from another location restores successfully |
| 3 | Dedicated API key and lower monthly limit for the backup model | Key-level limit set; Nod limit lowered |
| 4 | Negative Telegram test (second account) | No reply and no activity entry for the stranger |
| 5 | Restart test (host reboot) | Endpoint, Telegram and schedules work after reboot without manual steps |
| 6 | Certificate renewal check behind the proxy | Renewal observed or forced successfully |
| 7 | Monthly uptime report against the 99% target | First full month reported |

## Later (capability)

| # | Item | Done when |
|---|---|---|
| 8 | Second backup model from a different provider family | Failover test passes with each backup |
| 9 | Gmail workflow tests (read, draft, send with approval) | Same evidence as the Slack tests |
| 10 | Client-finding playbook: research, scoring, drafting with suppression-list checks | Documented process with legal checklist applied |

## Growth (multi-user, see scalability.md)

| Stage | Done when |
|---|---|
| 1: 10–100 users | Per-user isolation and budget tests pass |
| 2: 1,000–10,000 users | First cell, hibernation, model gateway; load test at 2× peak recorded |
| 3: 100,000+ users | Multiple cells, cell failover drill, 24/7 operations |
| 4: 1M+ users | Sustained load test at the modelled peak with 30% headroom |

## Availability targets by stage

| Stage | Target | Requires |
|---|---|---|
| Today | 99.0% | Monitoring (Verified 28 Nov 2026); restore drill (Roadmap) |
| Next | 99.5% | Off-server backups, restore under 2 h |
| Growth | 99.9% | Warm standby host or cell, automated failover |
