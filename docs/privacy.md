# Privacy and Data Handling

## Summary

The agent processes the owner's own data and the personal data of people the owner works with
(names, messages, email addresses in Slack, Gmail and Telegram). The owner is the controller of that data.
This page lists what is stored, where it goes, and how long it stays.

## Data inventory

| Data | Where it lives | Retention |
|---|---|---|
| Conversations, memory, schedules, activity log | PostgreSQL on the server | Until deleted by the owner |
| Workspace and browser files | Docker volumes on the server | Until deleted |
| Lead finder working files: public post text, links and poster profile links of the current candidates (`candidates.json`); hashes and dates of sent leads (`seen.json`, no names or post text); project counts per niche (`trends.json`) | Nod's workspace volume (`shared/leadfinder/state/`) | Candidates are replaced every run; sent-lead hashes are kept so a lead is never sent twice |
| Signed-in LinkedIn and Facebook sessions of the owner (browser profile cookies) | Browser volume (`nod-mehz_browser-data`) | Until the owner signs out or the volume is removed |
| Stored connections (ChatGPT sign-in, API keys, app connections) | Nod's encrypted vault | Until disconnected |
| Backups (all of the above plus `.env`) | Server, root-only | 14 nightly copies, older ones deleted automatically |
| Web server logs | Host (Caddy) | Host log rotation |

Product analytics to n8n Labs are switched off (`NOD_ANALYTICS_ENABLED=false`).

## Who else processes data

| Processor | What it receives | Notes |
|---|---|---|
| OpenAI (ChatGPT plan) | Prompts, conversation context, tool results for each request | Primary model |
| OpenRouter and the upstream model host | Same, when the backup runs; audio for transcription | Backup model; the upstream host can vary per request |
| n8n connection service and Composio | Content read from or sent to Slack and Gmail | Composio can keep a copy for up to a year (stated on Nod's connection page) |
| Telegram | Messages, photos and audio sent through the bot | Telegram's own terms |
| Slack, Google | Their own data, accessed with the owner's permission | — |
| Cloudflare | All web traffic to the agent (TLS proxy) | — |
| Hosting provider (EU, Germany) | Stored data at rest on the server | — |

International transfers: the server is in the EU; model providers and app services include US companies.
An operator handling EU personal data must assess transfer safeguards (see [legal-readiness.md](legal-readiness.md)).

## Minimisation in practice

- Ask the agent only for what is needed; avoid pasting identity documents, health or payment data.
- Prefer reading summaries over exporting whole mailboxes or channels.
- Disconnect apps that are not used.

## Deleting data

| What | How |
|---|---|
| A conversation or memory item | In Nod's interface |
| An app connection | Nod → Apps → Disconnect, then revoke in the app's own settings |
| Everything | Stop the stack, remove the `nod-mehz_*` volumes and backups (irreversible) |

Deleted data remains in nightly backups until they age out (14 days). Data already held by a processor
(for example Composio's copy) follows that processor's retention.

## Children and sensitive categories

The agent is for one adult business owner. It is not designed for children's data or for special
categories (health, biometrics) and should not be used for them.
