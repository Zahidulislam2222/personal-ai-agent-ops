# Changelog

All notable changes to this repository. Dates are UTC.

## [Unreleased]

### Changed (5 December 2026)
- Lead finder, after the owner's review of six runs (one usable lead in about 15): hard rejections for bait or
  fake posts, personal or in-person work and work that breaks another site's terms; browser posts record how
  the owner can reply (`reach`) and how many already did (`comments`), and unreachable or crowded posts are
  dropped; the report shows reach, replies and an optional proof per niche, and warns at the top when a site
  needs sign-in or ran no search; repeated poster-page posts are recognised; `min_leads` is 1 with free slots
  for older qualified leads; the "need a website" search is removed.

### Fixed (2 December 2026)
- Lead finder: a mistyped command no longer loses leads. Two scheduled runs had the model add a stray word to
  `mark-sent`, which failed and stopped the run with its selected leads undelivered. Extra words are now
  ignored and reported (`ignored_arguments`; misspelt options still fail), leads a run selected but never
  marked as sent come back in the next run with their judgment (`carried_over`), `finish` reports waiting leads,
  and the schedule instruction forbids hiding errors with `2>/dev/null` or `|| true`.

### Changed (1 December 2026, owner feedback on delivered leads)
- Lead finder drops posts whose title says full-time (unless it also says part-time), titles marked filled,
  closed or hired, and browser posts whose pay is marked full-time. New judge signals `mentions_full_time`,
  `outside_stack` (Bubble, Redpoint, IBM DB2), `staffing_contract` and `marked_filled` rank candidates down.
  The Bubble forum is no longer a source; the widest time window is 14 days (was 90). The playbook rejects
  only for the owner's reasons, plus staffing contracts and filled roles; Shopify stays in the stack.

### Added
- Lead finder (`leadfinder/`, [docs/lead-finder.md](docs/lead-finder.md)): a Nod schedule every 6 hours that
  collects free job sources (forums, Hacker News, RSS, Himalayas; Freelancer.com supported but switched off),
  searches LinkedIn and Facebook in Nod's signed-in browser, judges posts against the owner's skill areas, price
  floor and scam rules, and sends up to 5 new client leads to Telegram and Slack. A stdlib Python helper does
  every checkable step (dedupe, time windows, run lock, 16-minute browser deadline, judged-title check, budget
  floor, report text); `PLAYBOOK.md` and `SCHEDULE.md` instruct the model; `install_into_nod.py` uploads the files
  and proves SHA-256 parity. 307 unit tests, a hand-run mutation check (227 broken versions, all caught), ruff,
  mypy --strict and bandit in CI and pre-commit.

### Changed
- Nod's browser container gets a 4 GB memory limit (Nod ships 2 GB, which LinkedIn and Facebook pages exhausted)
  and `apply-compose-override.sh` applies a changed `compose.mehz.yaml` to the running release, recreating only
  the named services, refusing changes to services not named and restoring the previous file on failure or
  interruption (39 automated checks).
- Lead finder: posts read in the browser carry their stated pay (`budget`, any currency, per hour, day, week,
  month or year, or fixed, with `full_time` or the stated hours a week for pay per period). `add` converts it with
  `budget.fx_to_usd` (and `budget.hours_per_period` for full-time pay), drops pay below the floor, keeps posts
  whose budget it cannot read, and the report prints the pay. Report budget lines now name the unit for every
  source, Freelancer included ("USD 100-250 fixed", "USD 30 per hour"), and print plain digits. The playbook
  treats full-time salaried "contract" roles as jobs, tells Nod to save every short client request a search
  shows and not to cut searches short before the deadline. Found by live run 4 (2026-11-30), which delivered a
  full-time BDT salary as "budget not stated" and skipped fresh one-line Facebook requests.
- Lead finder playbook and docs use neutral wording for topics the owner does not take on and for a site that
  shows a check (skip it for that run); lead finder test files are named after what they test; docs gain the
  "Partly verified" and "Off" status labels, a status column for the acceptance criteria, and lead finder
  entries in the privacy data inventory and the security assets.
- CI semgrep excludes one audit rule (`httpsconnection-detected`), which matches every `HTTPSConnection` call;
  the reason is recorded in [docs/security.md](docs/security.md#scanner-exceptions).

## [1.0.0] — 2026-11-28

### Added
- Deployment layer for Nod (revision `d17c097`): checksum-verifying installer, fixed-subnet and CPU-limit override,
  Caddy site template rendered from `NOD_PUBLIC_URL`, nightly backups keeping 14 copies.
- Live failover test `nod-chatgpt-cutoff.sh` that cuts only the agent's ChatGPT connection and restores
  automatically.
- Automated tests for the template renderer (13 checks) and CI for gitleaks, Semgrep and shellcheck.
- Public documentation: architecture, model failover, integrations, security, privacy, legal readiness,
  reliability (99% target), a scalability model and roadmap toward 1M+ users (targets), costs, operations runbook, tests and evidence,
  decision records, roadmap.

### Verified on the live system
- ChatGPT-plan chat with no API cost; DeepSeek backup answering; mid-task failover in about 8 seconds.
- Telegram (text, photo, audio, reminders, approvals) and Slack (read, approved post).

### Changed
- Installer header now describes accurately that it repeats the checks of Nod's own installer.
