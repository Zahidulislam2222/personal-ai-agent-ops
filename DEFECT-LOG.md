# Defect Log

Defects that escaped a check, what missed them, and the gate added.

| Date | What escaped | Missed by | Fix | Gate added |
|---|---|---|---|---|
| 2026-11-28 | The failover cut-off script used live on 27 Nov added blocking rules before scheduling its restore timer and had no exit trap, so a failure in between could leave ChatGPT blocked for the agent until manual cleanup (it did not happen in the live run) | The script was not reviewed for failure paths before the root-run live test | Restore timer scheduled first; EXIT/HUP/INT/TERM traps until the cut is in place; bounded restore loop | Yes: fresh review of any root-run test script before live use; restore logic checked against a simulated firewall |
| 2026-11-28 | Installer header said it "uses Nod's own install.sh unchanged"; it actually repeats those checks itself and starts the stack with an override | Review read the code, not the comment | Header rewritten to describe the real behaviour | Yes: pre-publication review checks comments against behaviour |
| 2026-11-28 | Internal notes stated the app-connection provider keeps no data; Nod's connection page says it can keep a copy for up to a year | Relied on a summary instead of the primary source shown at connection time | Privacy documentation now quotes the connection page | Yes: processor retention is taken from the provider's own screen or terms |
| 2026-11-27 | Docker could not create the agent's networks on the shared host ("address pools fully subnetted"); install stopped | Host inventory did not check Docker address-pool headroom | Fixed `/28` subnets in `compose.mehz.yaml` | Yes: inventory step records free address ranges before installs |
