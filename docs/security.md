# Security

## Summary

The agent can read the owner's messages, use a browser, run code in a sandbox and act in connected apps.
The design goal is that only the owner can reach it, that it can only act inside its own sandbox, and that
outbound actions in other people's view (posts, emails) need the owner's approval.

This page states controls and their evidence. It does not claim the system is "secure" in general; the
residual risks are listed at the end.

## Assets

| Asset | Why it matters |
|---|---|
| Server token | Full access to the agent's web interface and API |
| Vault key | Decrypts stored connections (ChatGPT sign-in, API keys, app connections) |
| Database and volumes | Conversations, memory, schedules, workspace files |
| Browser profile | The owner's signed-in LinkedIn and Facebook sessions used by the lead finder (read only); anyone who can drive the agent's browser acts as the owner on those sites |
| Telegram bot token | Lets anyone holding it impersonate the bot |
| Connected apps | Slack and Gmail act as the owner |
| The host | Shared with other applications |

## Threats and controls

| Threat | Control | Status |
|---|---|---|
| Internet access to the agent | Server token required for the web interface and API (`401` without it); Nod binds to `127.0.0.1`; only Caddy is public; Cloudflare proxy in front | Verified (401 on `/api/*` without token; loopback-only bind) |
| Transport interception | HTTPS end to end (Cloudflare Full strict, Let's Encrypt origin certificate), HSTS, HTTP → HTTPS redirect | Verified |
| Clickjacking, MIME sniffing, indexing | `frame-ancestors 'none'` (Nod), `nosniff`, referrer policy, `noindex` | Verified on live responses, 28 Nov 2026 |
| Spoofed client IPs in logs | `X-Forwarded-For` taken from Cloudflare's header only when the peer is a Cloudflare address | Implemented |
| Strangers messaging the Telegram bot | One linked owner account via a one-time pairing code | Implemented; negative test pending |
| Agent posting or sending without consent | Nod's safety check plus approval card for sending, posting, buying or deleting | Verified for Slack posting |
| Prompt injection from web pages, emails or messages | Nod treats tool output as data; actions that leave the system need approval | Implemented by Nod; approval path verified |
| Code run by the agent escaping | Separate workspace and browser containers, own networks, egress firewall, capabilities dropped and read-only settings as shipped by Nod | Implemented (upstream design, unchanged) |
| Docker socket abuse | The `runtime` container reaches Docker only through Nod's proxy, which allows only non-privileged `exec` without environment overrides into the two named containers, plus `inspect` of those; everything else returns 403 | Code reviewed; bundle copy byte-identical to the reviewed source |
| Tampered application bundle | Installer checks the official bundle checksum, all inner checksums, source revision, architecture and the identity of every loaded image | Verified at install |
| Secrets in Git | Secrets only in root-owned `.env`; `.gitignore` rules; gitleaks pre-commit and CI; example files only | Verified: gitleaks found no leaks in the published files, 28 Nov 2026 ([testing.md](testing.md)) |
| Resource exhaustion affecting other apps on the host | CPU caps per container; memory limits; PostgreSQL 1 CPU / 1 GB | Implemented |
| Loss of data | Nightly backups, 14 kept, root-only | Implemented; restore drill on the roadmap |

## Residual risks (accepted or open)

1. **Docker socket proxy.** A flaw in Nod's proxy would expose host Docker, which is root-equivalent.
   Accepted because the proxy is small and was reviewed; tracked against upstream releases.
2. **Single shared host.** Another application's compromise on the same host could affect this one.
   Separate host is on the [roadmap](roadmap.md).
3. **Backups on the same host.** Host loss would lose backups too. Off-server encrypted copies are on the roadmap.
4. **Third-party retention.** Composio can keep app data up to a year (see [privacy.md](privacy.md)).
5. **Research preview.** Nod is labelled a research preview by n8n Labs; updates are applied deliberately,
   each through the verified installer.
6. **Owner identity in Slack.** Approved posts appear as the owner.

## Secret handling

| Secret | Stored in | Rotation |
|---|---|---|
| Server token, vault key, database password | `shared/.env` (root 0600) and the operator's private store | Token: change in `.env` and restart. Vault key: not rotatable in place (it encrypts stored connections); rotate by reconnecting apps after a fresh install |
| ChatGPT sign-in | Nod vault | Reconnect in Settings → Models |
| OpenRouter key | Nod vault | Create a new key, replace it in Nod, delete the old key |
| Telegram bot token | Nod vault | BotFather `/revoke`, then paste the new token |

Backups contain the `.env` and therefore the secrets; they are stored root-only and must be encrypted
before they ever leave the server.

## Scanner exceptions

| Rule | Where | Why it is excluded | Recorded |
|---|---|---|---|
| Semgrep `python.lang.security.audit.httpsconnection-detected` (CI, `p/security-audit`) | `leadfinder/leadfinder.py` (free-source fetches) and `leadfinder/install_into_nod.py` (upload to Nod) | The rule is an audit reminder that matches every `http.client.HTTPSConnection` call, even one given an explicitly verified TLS context (reproduced locally), so no code form passes it. Its concern is Python before 3.4.3, which did not verify certificates; both files run on Python 3.11 or later (Nod's workspace, CI on 3.11 and 3.15), where `HTTPSConnection` verifies certificates and host names by default. The helper refuses any non-HTTPS URL and any redirect to another host (unit-tested); the installer accepts only an `https://` Nod address. Every other `p/security-audit` rule still runs and fails the build | 1 December 2026; review when the Python floor or the HTTP code changes |

## Reporting a vulnerability

See [SECURITY.md](../SECURITY.md). Vulnerabilities in Nod itself should go to n8n Labs.
