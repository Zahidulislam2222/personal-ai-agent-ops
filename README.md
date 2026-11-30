# Personal AI Agent — ChatGPT with Automatic DeepSeek Backup

Self-hosted operations for a private, always-on AI agent. It works on a ChatGPT plan, switches to a
DeepSeek model by itself when ChatGPT fails, and works from the browser and Telegram, and reads and posts in Slack with approval.

The agent application is **[Nod](https://github.com/n8n-io/nod)** by n8n Labs (Apache-2.0). This repository holds
everything around it that makes it run safely on a shared Linux server, all written and tested here:

- a hardened deployment layer: fixed Docker networks, CPU limits, a loopback-only port, a Caddy edge
  behind Cloudflare, nightly backups and an installer that verifies every checksum;
- a **model-failover test** that cuts the agent's ChatGPT connection in the middle of a task and proves the
  backup model takes over;
- public documentation on architecture, security, privacy, reliability, scaling, operations and testing.

> Status (28 November 2026): live since 27 November 2026 and used by its owner. Every claim below links to a recorded
> check in [docs/testing.md](docs/testing.md). Goals that are not built yet appear only in
> [docs/roadmap.md](docs/roadmap.md) and are labelled as targets.

## What it does

| Capability | How it works | Verified |
|---|---|---|
| Chat on the owner's ChatGPT plan | Nod's "Sign in with ChatGPT" (no API key; plan usage) | Yes, $0 API cost per chat |
| Automatic backup model | DeepSeek "Flash Latest" through OpenRouter takes over when a ChatGPT call fails before answering | Yes, live cut-off test: switched in about 8 s and finished the task |
| Phone access | Private Telegram bot, linked to one owner account | Yes, text, photo and audio round trips |
| Team chat | Slack through Nod Apps; reads freely, **asks before posting** | Yes, read test and an approved post |
| Scheduled messages | One-time reminder sent by the agent at the due time | Yes, fired on time, once |
| Client lead finder | Recurring Nod schedule every 6 hours: free job sources plus LinkedIn and Facebook in the agent's signed-in browser, judged against the owner's skills and price floor, up to 5 new leads to Telegram and Slack ([details](docs/lead-finder.md)) | Yes, scheduled runs on time; latest live run sent 5 leads from the last 6 hours, 3 from LinkedIn and 2 from Facebook, at no API cost |
| Data safety | Nightly backup of the agent's database and files, 14 kept | Backup runs; restore drill is on the roadmap |

## Architecture at a glance

```mermaid
flowchart LR
  U[Owner: browser / Telegram] -->|HTTPS| CF[Cloudflare proxy]
  CF -->|HTTPS, Full strict| C[Caddy on the VPS]
  C -->|127.0.0.1 only| S[Nod server]
  S --- P[(PostgreSQL 17)]
  S --- B[Browser container]
  S --- W[Code workspace]
  S -->|primary| O[ChatGPT plan]
  S -->|backup on failure| R[OpenRouter: DeepSeek]
  S -->|apps| A[Slack / Gmail via Composio]
  T[Telegram] <--> S
```

Details: [docs/architecture.md](docs/architecture.md) · How failover works: [docs/model-fallback.md](docs/model-fallback.md)

## Repository layout

```
deploy/nod-mehz/
  install-nod-mehz.sh        checksum-verifying install/update (same checks as Nod's installer + this server's settings)
  compose.mehz.yaml          fixed /28 networks, CPU limits and a 4 GB browser memory limit layered on Nod's compose file
  apply-compose-override.sh  applies a changed compose.mehz.yaml to the running release (named services only, rolls back on failure)
  nod-mehz.caddy.template    Caddy site (hostname comes from NOD_PUBLIC_URL, never from the repo)
  render-caddy.sh            renders the template from the private .env
  backup-nod-mehz.sh         nightly backup using Nod's own backup.sh, keeps 14
  nod-mehz-backup.cron       schedule
  nod.env.example            configuration reference (no secrets)
  tests/nod-chatgpt-cutoff.sh  live failover test (root, auto-restoring)
  MANIFEST.sha256            integrity list checked by the installer
tests/render-caddy.test.sh   automated tests for the template renderer (runs in CI)
tests/apply-compose-override.test.sh  automated tests for the apply script (runs in CI)
leadfinder/                  lead finder: helper, config, playbook, schedule text, installer, tests
docs/                        public documentation (index: docs/README.md)
```

## Quick start (operators)

Requirements: Linux amd64 host with Docker Engine and Compose v2, Caddy as the host web server, a DNS name,
and the official Nod self-host bundle for the same revision.

1. Copy `deploy/nod-mehz/*` and the bundle (`nod-server-linux-amd64-<rev>.tar.gz` plus its `.sha256`) to
   `/srv/apps/nod-mehz/incoming/`.
2. Create `nod.env` from `nod.env.example`; generate every secret locally; set `NOD_PUBLIC_URL`.
3. Run as root: `bash /srv/apps/nod-mehz/incoming/install-nod-mehz.sh`.
4. Open the address, enter the server token, sign in with ChatGPT, add a backup model.

Full runbook, updates, backups and incident steps: [docs/operations.md](docs/operations.md).

## Documentation

| Topic | Document |
|---|---|
| Architecture and data flow | [docs/architecture.md](docs/architecture.md) |
| Model failover | [docs/model-fallback.md](docs/model-fallback.md) |
| Telegram, Slack, Gmail | [docs/integrations.md](docs/integrations.md) |
| Security model | [docs/security.md](docs/security.md) · [SECURITY.md](SECURITY.md) |
| Privacy and data handling | [docs/privacy.md](docs/privacy.md) |
| Law and regulation (US / EU) | [docs/legal-readiness.md](docs/legal-readiness.md) |
| Reliability and uptime objectives | [docs/reliability.md](docs/reliability.md) |
| Scalability model and roadmap toward 1M+ users (targets, not current capacity) | [docs/scalability.md](docs/scalability.md) |
| Costs | [docs/cloud-costs.md](docs/cloud-costs.md) |
| Lead finder | [docs/lead-finder.md](docs/lead-finder.md) · [leadfinder/README.md](leadfinder/README.md) |
| Operations runbook | [docs/operations.md](docs/operations.md) |
| Tests and evidence | [docs/testing.md](docs/testing.md) |
| Decisions | [docs/decisions.md](docs/decisions.md) |
| Roadmap | [docs/roadmap.md](docs/roadmap.md) |

## Credits and licence

- Nod © n8n Labs, Apache-2.0 — the agent application, its web interface and server.
- This repository © 2026 Zahidul Islam, Apache-2.0 — see [LICENSE](LICENSE) and
  [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

Maintainer: Zahidul Islam (MehZ Solution).
