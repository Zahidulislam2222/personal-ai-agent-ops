# Costs

## Running cost today

| Item | Cost | Notes |
|---|---|---|
| Claude API (main model since 4 December 2026) | Pay per use, owner's Anthropic account | Claude Opus 5.5 for chat and schedules, Claude Haiku 5.5 for Nod's small background jobs. About USD 140 a month for four lead-finder runs a day at the measured USD 1.13 a run, more when LinkedIn and Facebook are signed in; see below |
| ChatGPT plan | Ended 4 December 2026 | Was the main model, at no extra cost, until the subscription ended |
| Server | Existing shared VPS | No new server was bought; Nod uses capped CPU and memory on it |
| Cloudflare, Let's Encrypt | No additional cost | Existing DNS and proxy; free certificates |
| External uptime monitor | Free plan | 5-minute checks |
| OpenRouter (backup model, voice) | Pay per use | See below |

## Measured per-request costs (OpenRouter)

| Request | Tokens | Cost |
|---|---|---|
| Backup answer, short reply | 16,345 in / 21 out | $0.000599 |
| Backup answer during failover | 15,033 in / 641 out | $0.000862 |
| Backup final answer | 15,718 in / 387 out | $0.000363 |
| Voice message, 6 seconds | transcription | $0.000525 |

Source: Nod activity log and OpenRouter request log, 27–28 November 2026. Total test spend for all live
failover and integration tests: under $0.01.

## Measured costs on Claude (Anthropic API)

| Request | Cost |
|---|---|
| A one-line test message in Nod's long main chat thread (4 December, 22:49 UTC) | USD 2.11 (Opus 5.5 reply plus Haiku 5.5 background work): Nod sends the whole thread's history with every message |
| First scheduled lead-finder run (5 December, 00:00 UTC; LinkedIn and Facebook signed out, so less browsing than a full run) | USD 1.13 |

Estimate before the switch: the ChatGPT-plan runs from 30 November to 4 December used about USD 38 of model time
at GPT-6.2 Astra list prices, about USD 2 a run; Claude Opus 5.5 lists at half those prices. Chats in the long main
thread cost far more than a fresh one; start a new chat in Nod for one-off questions.

## Spending controls

| Control | Where | Recommended setting |
|---|---|---|
| Monthly API spending limit (all model use since 4 December) | Nod → Usage | USD 200 (set); every Claude call counts toward it |
| Automatic preparation allowance | Nod → Usage | Off, or $5 |
| Credit limit on the API key | OpenRouter → Keys | A dedicated key for the agent with its own limit |

Until 4 December, usage on the ChatGPT plan did not count toward Nod's API limit; since the switch to Claude every model call does.

## Cost at larger scale

At scale, model tokens dominate (see [scalability.md](scalability.md)). Planning rule of thumb from the
observed context sizes: about 20,000 input tokens per request. Cost per active user therefore depends far
more on the chosen model and context caching than on servers.
