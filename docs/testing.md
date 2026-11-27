# Tests and Evidence

Every check below was run against the live deployment or this repository. Dates are 2026; times UTC.

## Automated (in this repository, runs in CI)

| Test | Command | Result |
|---|---|---|
| Caddy template renderer: valid hostname, only the placeholder changes, CRLF, upper case, quoted values, last value wins; rejects 17 malformed or unsafe values (IP address, port, path, shell and Caddy characters, over-long name) with a message and no output file; missing value, missing file, usage | `bash tests/render-caddy.test.sh` | 29/29 pass, 28 Nov (suite also fails 12 checks when validation is removed) |
| Shell scripts lint | `shellcheck` 0.10.0, all scripts | No findings, 28 Nov; runs in CI |
| Failover restore command against a simulated firewall: removes only test rules; stops if a delete fails | Local check | Pass, 28 Nov |
| Secret scan of the published files | gitleaks 8.30.1 | No leaks, 28 Nov; runs in pre-commit and CI |
| Address check: every IPv4-like string in tracked files is on an exact allowlist | CI | Runs in CI |
| Static analysis | Semgrep `p/security-audit` | Runs in CI |

## Deployment integrity

| Check | Result | Date |
|---|---|---|
| Bundle archive integrity and official checksum | Pass | 27 Nov |
| All 12 checksums inside the bundle | Pass | 27 Nov |
| Docker proxy in the bundle byte-identical to the reviewed upstream source | Pass | 27 Nov |
| Bundle compose file differs from source only by prebuilt images | Pass | 27 Nov |
| Template rendered with the live configuration equals the live Caddy site (SHA-256) | Pass | 28 Nov |
| Live cron file, staged compose override and backup script equal the repository versions before the 28 Nov review fixes (SHA-256) | Pass | 28 Nov |
| Review-fixed installer re-run on the live server (same release): all 8 steps passed, including rendering the Caddy site from the template, validation and reload; first backup saved; all six services healthy | Pass | 28 Nov |
| After that run, the live backup script, cron file and Caddy site equal the repository versions (SHA-256 `57277011…`, `e7023685…`, rendered `6f0731bd…`); public endpoint 200, API 401 without token | Pass | 28 Nov |

## Live system

| Check | Result | Date |
|---|---|---|
| Nod listens on loopback only; fixed networks created; Caddy site and cron installed | Pass | 27 Nov |
| HTTPS directly and through Cloudflare; HSTS; HTTP → HTTPS redirect | Pass | 27 Nov |
| Response headers on the live site: HSTS, `frame-ancestors 'none'`, `nosniff`, referrer policy, `noindex`; HTTP 308 to HTTPS; API 401 without token | Pass | 28 Nov |
| External uptime monitor: HTTPS check every 5 minutes, email alerts | Pass: Up, 100% since creation | 28 Nov |
| API endpoints without the server token return 401 | Pass | 27 Nov |
| First backup completed (installer step) | Pass | 27 Nov |
| Chat on the ChatGPT plan: billed to the plan, no API cost | Pass | 28 Nov |
| Backup model answers inside Nod (one message, primary temporarily set to DeepSeek) | Pass: correct answer, $0.0006 | 28 Nov 00:18 local |
| **Mid-task failover:** ChatGPT cut for Nod only during a six-step task | Pass: two failed calls, backup answered about 8 s after the first failure, task 6/6, automatic restore, next message back on ChatGPT | 27 Nov 18:26–18:31 |
| Slack connection and read-only listing (one read action) | Pass | 27 Nov 18:44 |
| Telegram pairing and text round trip | Pass | 27 Nov 18:59 |
| Slack summary of two channels requested from Telegram (three read actions only) | Pass | 27 Nov 19:02 |
| Slack post requires approval; posted once after approval | Pass | 27 Nov 19:03 |
| Reminder sent by the agent on its own, once, on time | Pass (due 19:06:08, sent 19:06:17) | 27 Nov |
| Photo through Telegram read correctly | Pass | 27 Nov 19:07 |
| Audio through Telegram understood without caption | Pass (generated speech file, not a microphone recording) | 27 Nov 19:08 |

## Not yet tested (tracked in the roadmap)

- Restore of a backup into a fresh project.
- A non-linked Telegram account receiving no reply.
- Survival of the Telegram connection across a server restart.
- Certificate renewal behind the Cloudflare proxy.
- A quota-exhaustion switch (cannot be triggered safely on a real plan).
- Load tests (see [scalability.md](scalability.md)).
