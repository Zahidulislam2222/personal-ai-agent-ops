# Scalability: From One Owner to 1M+ Users

## Where it stands

This deployment serves **one owner**. Nod is a personal agent: each person gets their own agent with its
own memory, browser and code workspace. Growing to many users therefore means running many isolated
agents, not making one agent bigger. Everything below "Today" is a design with stage gates, not something
already built or load-tested.

## Today (measured)

| Resource | Value |
|---|---|
| Users | 1 |
| CPU limits | server 2, browser 2, workspace 1.5, database 1, helpers 0.25 each |
| Memory limits | server and workspace 2 GB each; browser 4 GB (raised from Nod's 2 GB because LinkedIn and Facebook pages exhausted it; applied 2026-11-30 with `apply-compose-override.sh`; a run's peak was 2,331 MiB); database 1 GB |
| Upstream sizing guidance | 2 CPU, 8 GB RAM, 50 GB disk per agent |
| Model context per call (observed) | 11k–48k input tokens; 4–641 output tokens |
| Backup model cost per call (observed) | $0.0004–$0.0009 |

The observed context size matters most for scale: every request carries the agent's instructions, memory
and tool descriptions, so **model usage, not web traffic, dominates cost and throughput** at scale.

## Capacity model for 1M registered users

Assumptions (to be replaced by measurements at each stage):

| Assumption | Value |
|---|---|
| Registered users | 1,000,000 |
| Peak concurrent active agents | 5% → 50,000 |
| Requests per active agent | 1 per minute |
| Input tokens per request | 20,000 (middle of the observed range) |
| Active agent footprint | 0.25 vCPU and 0.75 GB RAM average; browser started only when used |
| Idle agents | Hibernated: state in the database and object storage, no running containers |

Derived peak demand:

| Quantity | Estimate |
|---|---|
| Model requests | about 830 per second |
| Model input tokens | about 1 billion per minute |
| Compute for active agents | about 12,500 vCPU and 37.5 TB RAM (about 400 hosts of 32 vCPU / 128 GB) |
| Simultaneous connections at the edge | 50,000 long-lived streams |

These numbers show the two hard limits: model-provider rate limits and spend, and per-user sandboxes.
They are planning inputs, not measured capacity.

## Target architecture (roadmap)

```mermaid
flowchart LR
  E[Global edge: CDN, WAF, rate limits] --> CP[Control plane: sign-up, billing, provisioning]
  E --> RT[Router: user to cell]
  RT --> C1[Cell 1: up to ~5,000 users]
  RT --> C2[Cell 2]
  RT --> CN[Cell N]
  C1 --> GW[Model gateway: budgets, quotas, failover across providers]
  C1 --> DB[(Per-cell PostgreSQL cluster)]
  C1 --> OS[(Object storage: hibernated state, backups)]
```

- **Cells:** independent units (Kubernetes namespace pool or Nomad cluster) holding a few thousand users,
  their own database cluster and storage. A cell failure affects only its users.
- **Per-user sandbox:** workspace and browser in a stronger isolation runtime (gVisor or Kata Containers),
  started on demand and stopped when idle.
- **Model gateway:** per-user budgets and quotas, provider failover (the same primary/backup idea used here),
  caching of repeated context where providers support it, and back-pressure when providers rate-limit.
- **Scheduler:** reminders and background work run from a shared queue so hibernated agents still fire on time.
- **Edge:** WAF and per-user rate limits; streaming responses over HTTP/2.

## Stage gates

| Stage | Users | Shape | Must be proven before moving on |
|---|---|---|---|
| 0 (today) | 1 | One host, one agent | Failover, backups, monitoring: Verified; restore drill: Roadmap |
| 1 | 10–100 | One agent stack per user on 2–5 hosts, provisioning script | Isolation tests between users, per-user budgets, restore per user |
| 2 | 1,000–10,000 | First cell on Kubernetes, hibernation, model gateway | Load test at 2× expected peak, p95 first-token latency under 3 s, cost per active user |
| 3 | 100,000+ | Multiple cells, multi-region | Cell failover drill, provider rate-limit contracts, 24/7 operations |
| 4 | 1M+ | Many cells across regions | Sustained load test at the modelled peak, capacity headroom 30% |

Each stage requires its own load test with recorded results before the next. None of these load tests has
been run yet.

## What would need to change upstream

Nod is a single-owner application in research preview. Multi-user hosting at stage 1 and beyond needs either
n8n Labs' own hosted offering or a provisioning layer around Nod. That choice is recorded in
[decisions.md](decisions.md) when it is made.
