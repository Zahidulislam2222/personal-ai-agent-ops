# Documentation

Public documentation for the Personal AI Agent deployment. Written for two readers:

- **Clients and decision makers:** start with the summaries at the top of each page,
  [reliability.md](reliability.md), [security.md](security.md) and [privacy.md](privacy.md).
- **Developers and operators:** [architecture.md](architecture.md), [operations.md](operations.md),
  [model-fallback.md](model-fallback.md) and [testing.md](testing.md).

## How to read status labels

Every capability is labelled with one of these words. Nothing is presented as done unless a check exists.

| Label | Meaning |
|---|---|
| **Verified** | Executed and checked on the live system; evidence in [testing.md](testing.md) |
| **Implemented** | In place and running, but not yet checked on the live system (unit tests may exist) |
| **Built** | Code and tests exist in this repository and pass, but it is not deployed to the live system yet |
| **Failed** | Run on the live system and did not work; the reason and the fix are in [testing.md](testing.md) |
| **Partly verified** | Run on the live system; the parts that worked and the parts that failed or were not checked are named in the row |
| **Off** | Switched off on purpose by the owner; the code is kept and one setting turns it back on |
| **Target** | A measurable objective with a measurement in place or planned |
| **Roadmap** | Designed, not built. Listed in [roadmap.md](roadmap.md) with entry criteria |

## Index

| Page | Contents |
|---|---|
| [architecture.md](architecture.md) | Components, network boundaries, data flow, deployment layout |
| [model-fallback.md](model-fallback.md) | Primary/backup model behaviour from the Nod source, measured switch time |
| [integrations.md](integrations.md) | Telegram, Slack and Gmail: what the agent may do and what it asks first |
| [lead-finder.md](lead-finder.md) | Client project leads every 6 hours: sources, filtering, de-duplication, delivery |
| [security.md](security.md) | Threat model, controls, residual risks |
| [privacy.md](privacy.md) | Data inventory, processors, retention, deletion |
| [legal-readiness.md](legal-readiness.md) | US and EU laws that can apply, and what an operator must do |
| [reliability.md](reliability.md) | Uptime objective (99%), error budget, recovery objectives, failure modes |
| [scalability.md](scalability.md) | Capacity today and the staged path to 1M+ users |
| [cloud-costs.md](cloud-costs.md) | Running costs, measured per-request costs, spending limits |
| [operations.md](operations.md) | Install, update, backup, restore, monitoring and incident runbook |
| [testing.md](testing.md) | Every check run, with date and result |
| [decisions.md](decisions.md) | Architecture decision records |
| [roadmap.md](roadmap.md) | What comes next, in order, with entry criteria |
