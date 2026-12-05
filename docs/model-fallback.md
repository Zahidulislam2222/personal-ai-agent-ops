# Model Failover: Claude First, DeepSeek as Backup

## Summary

- **Primary (since 4 December 2026):** Claude Opus 5.5 (medium effort) on the owner's Anthropic API key, billed per
  token; Nod's light model for small background jobs is Claude Haiku 5.5. Until 4 December the primary was the
  owner's ChatGPT plan; when that subscription ended, Nod showed "reconnect" and the 18:00 UTC lead-finder run
  failed instead of switching (an expired sign-in is not a failover case, see below).
- **Backup:** `~deepseek/deepseek-flash-latest` through OpenRouter, an alias that always points to the newest
  DeepSeek Flash model (DeepSeek V4.1 Flash 1017 on 28 November 2026).
- **Measured (27 November, with ChatGPT as primary):** with ChatGPT deliberately cut off in the middle of a task, the backup answered about
  **8 seconds** after the first failed call and the task completed. No action was needed from the owner.

## How Nod decides to switch

From Nod's source (`src/providers/pi/fallback.ts`, revision `d17c097`) and Nod's model documentation:

| Situation | What happens |
|---|---|
| A call fails **before** any answer text is streamed | The next model in the list is tried. Retryable errors (rate limit, overload, timeout) get Nod's single retry first |
| Quota or plan limit reached | Switches at once (Nod documentation; not reproduced here, a plan limit cannot be triggered safely) |
| The answer has **started** streaming, then the connection drops | That reply ends with an error; no switch for that reply |
| The ChatGPT sign-in is rejected or expired | Nod asks the owner to reconnect; it does not switch (seen live: the 4 December 18:00 UTC run failed with "Reconnect the ChatGPT plan connection") |
| Conversation too large for the backup's context window | Nod skips that backup and reports why |
| After a switch | The rest of that run stays on the backup; the next message starts on the primary again |

Up to three backup models can be listed. Nod's interface shows the chain as
"When you talk to Nod, it uses … If it's busy or unavailable, Nod tries …".

## The live failover test

This test ran while ChatGPT was the primary; it has not been repeated with Claude as the primary.

`deploy/nod-mehz/tests/nod-chatgpt-cutoff.sh` proves the behaviour on the real server without touching
anything else:

- It cuts **only** traffic from Nod's own Docker networks to `api.openai.com` (where ChatGPT-plan calls go),
  using TCP resets for both new connections (matched by TLS server name) and existing ones (matched by
  address). OpenRouter stayed reachable (the backup answered during the test). The address rule blocks
  every port on `api.openai.com`'s addresses, so another OpenAI host sharing them, such as the sign-in
  server, is cut too for the duration of the test.
- In `test` mode it waits until Nod is actually working on ChatGPT, cuts 25 seconds later, and restores
  automatically after 5 minutes through a systemd timer that runs an inline command (editing the script
  later cannot change what runs as root).
- Script version: the live test ran on 27 November with an earlier revision. After a review, the published
  script schedules the restore timer before adding any rule, removes all test rules on any exit or signal
  before the cut is in place, and bounds the restore loop. The matching rules and timings are unchanged.
  The revised script has passed lint and a restore check against a simulated firewall; it has not yet been
  re-run on the server.

### Result, 27 November 2026 (UTC)

| Time | Event |
|---|---|
| 18:26:16 | ChatGPT plans the six-step task |
| 18:26:30 | ChatGPT connection cut for Nod |
| 18:26:32 – 18:27:49 | Six steps run on schedule, 15 s apart |
| 18:27:49 | Next ChatGPT call fails |
| 18:27:53 | Retry fails |
| 18:27:57 | **Backup answers** (DeepSeek V4.1 Flash 1017) |
| 18:27:59 | Final answer; task complete 6/6 |
| 18:31:30 | Automatic restore; next message answered by ChatGPT on the plan |

Evidence: Nod's activity log (two failed calls, then calls with provider `openrouter`, billing `api`) and
OpenRouter's own request log (two DeepSeek V4.1 Flash 1017 requests from the app "nod", $0.000862 and
$0.000363).

## Known display quirk

Nod's Usage page labels backup calls with the primary model's name. The provider field and cost show the
truth; OpenRouter's log shows the exact model. Check those, not the label.

## Cost behaviour

| Path | Billing |
|---|---|
| Claude primary (since 4 December) | Owner's Anthropic account, per token: Opus 5.5 USD 4 input / 20 output per million tokens (cache reads 0.20) |
| ChatGPT primary (until 4 December) | Owner's ChatGPT plan, $0 per request in Nod |
| DeepSeek backup | OpenRouter credits: about $0.0004–$0.0009 per call at 15k input tokens |
| Voice messages | Transcribed through OpenRouter (`openai/gpt-transcribe`), about $0.0005 per 6 seconds |

Spending controls are described in [cloud-costs.md](cloud-costs.md).
