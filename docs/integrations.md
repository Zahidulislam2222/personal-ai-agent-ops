# Integrations: Telegram, Slack and Gmail

## Summary

| Channel or app | Status | What the agent may do | What needs approval |
|---|---|---|---|
| Web interface | Verified | Everything Nod offers | Sending, buying or deleting anything not asked for |
| Telegram (private bot) | Verified | Chat, photos, audio, reminders | Same as above, with approval buttons in Telegram |
| Slack | Verified | Read channels and history | **Posting** (shows channel, account and exact text first) |
| Gmail | Implemented (connected) | Per Nod's Gmail app | Sending |

## Telegram

- A dedicated bot created with Telegram's BotFather. Its token is stored only in Nod's encrypted vault and in
  the operator's private credential store.
- **Pairing:** Nod shows a one-time code (link valid 15 minutes). Sending `/start <code>` to the bot links the
  owner's Telegram account as the only allowed account. A plain `/start` does nothing.
- Nod answers only in the private chat with the bot, not in groups (Nod's documented behaviour).
- Verified on 27–28 November 2026: text round trip, Slack questions asked from Telegram, an approval card
  with **Post message / Cancel** buttons, a reminder sent by the agent on its own, a photo read correctly,
  and an audio message understood without any caption.
- Not yet verified: that a second, non-linked Telegram account gets no answer (needs another account).

## Slack

- Connected through Nod Apps, which uses Composio through n8n's hosted connection service. The owner
  approves Slack's permission screen.
- **Identity:** messages the agent posts appear under the owner's own Slack name, not as a bot. Readers
  cannot tell the agent wrote them. This is why posting always needs approval.
- Verified: listing channels (one read action), summarising two channels (three read actions, all
  marked read-only in the activity log), and an approved post that appeared exactly once.
- Nod does not watch Slack for new messages on its own (Slack triggers are not supported in this Nod
  version); it reads Slack when asked.

## Gmail

- Connected by the owner through Nod Apps (same connection service as Slack).
- Not covered by a dedicated test in this repository yet.

## Data path and retention for apps

What the agent reads from or sends to Slack and Gmail passes through n8n's connection service and
Composio, encrypted in transit. Nod's own connection page states that **Composio can keep a copy for up
to a year**. Details and the full processor list: [privacy.md](privacy.md).

## Disconnecting

- Slack or Gmail: Nod → Apps → the app → Disconnect. Also revoke the app in Slack or Google account settings.
- Telegram: Nod → Channels → Telegram → Disconnect; then `/revoke` the token in BotFather.
