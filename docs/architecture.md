# Architecture

## Summary

One private agent for one owner, running on a shared Linux server. The agent application is Nod
(n8n Labs, Apache-2.0), installed from its official, checksum-verified server bundle. This repository adds
the deployment layer: network isolation, resource limits, the HTTPS edge, backups and failover testing.

## Components

| Component | Role | Notes |
|---|---|---|
| Cloudflare | DNS and HTTPS proxy in front of the server | Proxied record, SSL mode Full (strict) |
| Caddy 2.11 (host) | TLS termination with a Let's Encrypt certificate, reverse proxy | Site rendered from `nod-mehz.caddy.template` |
| Nod server | Web interface, API, agent loop, scheduler, Telegram channel | Listens on `127.0.0.1` only |
| PostgreSQL 17 | Conversations, memory, schedules, settings, encrypted vault | Internal network only, 1 CPU / 1 GB cap |
| Browser container | Headless browser the agent can use | Separate network |
| Workspace container | Sandboxed shell for code the agent runs | Separate network |
| Runtime (Docker proxy) | Lets the server `exec` into its own workspace/browser only | Allow-list proxy in front of the Docker socket |
| Workspace firewall | Egress control for the workspace | Nod's own component |

## Network layout

```mermaid
flowchart TB
  subgraph Internet
    user[Owner devices]
    tg[Telegram API]
    llm[ChatGPT / OpenRouter]
    apps[Slack / Gmail via Composio]
  end
  subgraph Edge
    cf[Cloudflare]
  end
  subgraph VPS[Shared Linux VPS]
    caddy[Caddy :443]
    subgraph nod[Docker project nod-mehz]
      server[server 127.0.0.1:18123]
      pg[(postgres)]
      br[browser]
      ws[workspace]
      rt[runtime proxy]
      fw[workspace firewall]
    end
  end
  user --> cf --> caddy --> server
  server --- pg
  server --- rt
  rt -. exec only .- br
  rt -. exec only .- ws
  ws --- fw
  server --> llm
  server --> apps
  server <--> tg
```

Docker networks use fixed `/28` ranges (`compose.mehz.yaml`). The host already runs many projects and has no
free automatic address pools, so every network is assigned explicitly. Five networks separate
backend, control, outbound, browser and workspace traffic.

## Request flow (chat message)

1. The browser or Telegram sends a message. The browser path passes Cloudflare → Caddy → Nod; Telegram
   reaches Nod through the bot integration.
2. Nod authenticates the request (server token for the web interface; linked account for Telegram).
3. A light model updates memory; the main model plans and answers. Tool calls (Slack read, schedule,
   code) run with Nod's safety check step; actions that send or change data wait for approval.
4. If a model call fails before it starts answering, Nod moves to the backup model (see
   [model-fallback.md](model-fallback.md)).
5. The reply returns on the same channel. Every step is written to Nod's activity log, including model,
   token counts, billing source and cost.

## Deployment layout on the server

```
/srv/apps/nod-mehz/
  incoming/            uploaded files, verified against MANIFEST.sha256 and the bundle checksum
  shared/.env          secrets and settings (root, 0600)
  releases/<revision>/ unpacked bundle (root, 0700)
  current ->           symlink to the active release
  backups/<UTC time>/  nightly backups, newest 14 kept (root, 0700)
/etc/caddy/sites.d/nod-mehz.caddy   rendered from the template
/etc/cron.d/nod-mehz-backup          nightly schedule
```

Installed revision: Nod `d17c097` (three commits after `nod-v0.10.1`), installed 27 November 2026.

## Configuration boundary

| Kind | Where | Examples |
|---|---|---|
| Secrets | `shared/.env` (root 0600), never in Git | server token, vault key, database password |
| Deployment settings | `shared/.env` | `NOD_PUBLIC_URL`, port, memory limits |
| Server-specific infrastructure | `compose.mehz.yaml`, Caddy template | subnets, CPU caps, headers |
| Owner settings | Nod's encrypted vault and database | model choice, backups, app connections |

## Design rules

- The application bundle is never modified: verification proves the running code equals the reviewed
  upstream revision; local needs are layered with an override file.
- Nothing listens publicly except Caddy. Nod binds to loopback.
- The hostname is configuration: the Caddy site is rendered from `NOD_PUBLIC_URL`, so this repository
  contains no live address.
