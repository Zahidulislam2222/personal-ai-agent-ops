# Costs

## Running cost today

| Item | Cost | Notes |
|---|---|---|
| ChatGPT plan | Owner's existing subscription | Covers all normal chat and the memory model in Nod |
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

## Spending controls

| Control | Where | Recommended setting |
|---|---|---|
| Monthly API spending limit for usage beyond the ChatGPT plan | Nod → Usage | Lower the default ($200) to a small amount such as $5 |
| Automatic preparation allowance | Nod → Usage | Off, or $5 |
| Credit limit on the API key | OpenRouter → Keys | A dedicated key for the agent with its own limit |

Usage on the ChatGPT plan does not count toward Nod's API limit; only backup-model and voice calls do.

## Cost at larger scale

At scale, model tokens dominate (see [scalability.md](scalability.md)). Planning rule of thumb from the
observed context sizes: about 20,000 input tokens per request. Cost per active user therefore depends far
more on the chosen model and context caching than on servers.
