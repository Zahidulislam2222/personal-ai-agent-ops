# Architecture Decision Records

## ADR-001: Nod instead of a workflow-built agent

- **Context:** The owner pays for a ChatGPT plan and wants an always-on agent with an automatic backup model.
  A workflow tool's AI agent node was evaluated first and works, but it accepts only paid API keys.
- **Decision:** Use Nod, which signs in with ChatGPT (plan usage) and has built-in backup models.
- **Consequences:** Normal use costs nothing extra; the application is a research preview maintained upstream,
  so updates are applied deliberately through the verified installer.

## ADR-002: Server instead of the owner's computer

- **Context:** The desktop app only works while the computer is awake.
- **Decision:** Run the official server bundle on an existing Linux VPS.
- **Consequences:** Always available, reachable from the phone; shares a host with other apps, so CPU and
  memory are capped.

## ADR-003: Verified upstream bundle, never modified

- **Decision:** Install the official bundle after checking every checksum and image identity; apply server
  needs only through `compose.mehz.yaml`.
- **Consequences:** The running code is provably the reviewed upstream revision; local changes are small and visible.

## ADR-004: Fixed Docker subnets

- **Context:** The host's automatic Docker address pools were exhausted; the first install failed.
- **Decision:** Assign each network a fixed `/28` from a block registered for this project.
- **Consequences:** Restores and parallel installs must also pick free ranges explicitly.

## ADR-005: DeepSeek Flash "latest" alias as the backup

- **Decision:** Use OpenRouter's `~deepseek/deepseek-flash-latest`, which always points to the newest Flash model.
- **Consequences:** No manual change when a new Flash version ships; behaviour can change with the model,
  so the failover test is repeated after model changes.

## ADR-006: Hostname as configuration

- **Decision:** The Caddy site is a template rendered from `NOD_PUBLIC_URL`; the repository holds no live address.
- **Consequences:** The public repository contains no live address. The endpoint itself is not secret (a hostname can be guessed and appears in public certificate logs); it is protected by the server token and TLS, not by obscurity. Byte-identical output proven against the live file.

## ADR-007: Live failover test by network cut-off

- **Decision:** Prove failover by resetting only the agent's connections to the primary provider, with automatic restore.
- **Consequences:** Tests the real code path with real providers at a cost under one cent; requires root and
  is scoped to the agent's own networks.

## ADR-007: Claude Opus 5.5 on an API key as the main model

- **Context:** The owner's ChatGPT subscription ended on 4 December 2026. Nod treats an expired sign-in as a
  reconnect request, not a failover, so the scheduled lead-finder run failed instead of moving to the backup.
- **Decision:** The owner connected an Anthropic API key in Nod and chose Claude Opus 5.5 (medium effort) as the
  main model over Claude Sonnet 5.5 (half the price, not measured on this job); Nod set Claude Haiku 5.5 as its
  light model. DeepSeek Flash on OpenRouter stays the backup (ADR-005).
- **Consequences:** Every model call is billed per token (about USD 140 a month for the lead finder at the measured USD 1.13 a run;
  Nod's monthly limit is USD 200). Chats in a long thread are expensive because the history is sent each time.
  The failover test (model-fallback.md) has not been repeated with Claude as the primary.
