# Reliability and Uptime

## Summary

| Objective | Target | How it is measured | Status |
|---|---|---|---|
| Agent web endpoint availability | **99.0% per calendar month** (error budget about 7 h 12 min per 30 days) | External HTTPS check every 5 minutes | Target; monitor Verified Up 28 November 2026, measurement from that date |
| Answering when one AI provider fails | The other provider answers within 30 s of the first failed call | Live failover test | Verified: about 8 s |
| Recovery point (data loss on software or database failure) | ≤ 24 h | Nightly backup at 22:47 server time, 14 kept | Implemented |
| Recovery point (loss of the whole server) | ≤ 24 h | Needs off-server copies | Roadmap |
| Recovery time (rebuild and restore) | ≤ 4 h | Restore drill | Target; drill on the roadmap |

99% is the objective for a single-server deployment. It is not yet a measured achievement: the monthly
figure becomes meaningful after the first full month of checks. Higher targets need the redundancy
described below.

## What is monitored

| Signal | Source |
|---|---|
| Public endpoint up/down, response time | External monitor (5-minute interval, alerts by email) |
| Container health | Docker health checks shipped with Nod (the server's own `/api/health`, authenticated) |
| Model failures and switches | Nod activity log: failed calls, provider, billing source, cost |
| Backup success | Backup log on the server (`nod backup ok` line per night) |

## Failure modes

| Failure | Effect | Mitigation | Evidence |
|---|---|---|---|
| ChatGPT unavailable or quota exhausted | Calls fail | Automatic switch to DeepSeek backup | Verified (live cut-off) |
| ChatGPT drops mid-answer | That reply fails | Ask again; next call can switch | Implemented (Nod source) |
| ChatGPT sign-in expires | Agent asks to reconnect | Owner reconnects in Settings | Implemented (Nod source) |
| Both model providers down | Agent cannot answer | Up to three backups can be configured | — |
| Nod server crash | Endpoint returns an error | Docker restart policy and health check; monitor alerts | Implemented |
| Database corruption | Data loss | Restore from nightly backup | Restore drill pending |
| Host failure | Full outage | Rebuild on a new host from bundle + backup | Needs off-server backups |
| Disk full | Writes fail | Backup retention limit (14); host monitoring | Implemented |
| Cloudflare incident | Endpoint unreachable | Wait or switch DNS to direct (certificate is valid at origin) | — |

## Error-budget policy

- Budget spent below 50% in a month: normal updates.
- Above 50%: only fixes and security updates; investigate the main cause.
- Budget exhausted: freeze changes until the cause is fixed and documented.

## Path to higher availability

| Target | Needed |
|---|---|
| 99.5% | Off-server encrypted backups, tested restore under 2 h, documented update window |
| 99.9% | Second host in another location with a warm standby (database replication), health-based DNS failover, tested failover drill |
| 99.95%+ | Multi-region active/standby cells, automated failover, on-call rotation |
