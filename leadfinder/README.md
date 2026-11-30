# Lead finder (runs inside Nod)

Every 6 hours Nod looks for new posts by clients who want to hire for project work (automation and n8n
workflows, websites, web apps, AI agents, WordPress, software) and sends up to 5 new, relevant leads to
the owner on Telegram and Slack, widening the time window to find at least 2. It never contacts, applies to or replies to anyone; it only reads and reports.

## Parts

| File | Role |
|---|---|
| `leadfinder.py` | Helper Nod runs in its workspace: fetches the free API and feed sources, filters, removes leads already sent, widens the time window, records sent leads. Python standard library only. |
| `config.json` | Every changeable value: sources, search words, windows, limits, budget floor, exchange rates, timeouts. The fingerprint length stays in `leadfinder.py` on purpose: changing it would silently invalidate every stored text key. |
| `PLAYBOOK.md` | What Nod does in its own browser (the LinkedIn and Facebook search plan, Reddit, Craigslist New York, web search) and how it judges each lead. |
| `SCHEDULE.md` | The schedule instruction saved in Nod (every 6 hours). |
| `install_into_nod.py` | Uploads the files to Nod and sends the setup message through Nod's own API. |
| `tests/` | Automated tests with saved sample responses (no network). |

## Acceptance criteria

| # | Criterion | How it is checked | Status |
|---|---|---|---|
| A1 | A run collects candidates from every enabled free source; one failing source never stops the others and is reported by name | Unit test with a failing source; live `collect` | Verified (live `collect`) |
| A2 | Candidates are normalized: source, id, link, title, text, posting time (UTC), age, budget and currency when known | Unit tests per source adapter | Verified (live runs) |
| A3 | The only word-based drop is a `[For Hire]`, `[For-Hire]`, `[Offer]` or `[Offering]` tag at the start of the title (a body that says "no [For Hire] replies" is kept). Every other word list adds a signal for Nod's judge instead (`service_match`, `looks_like_self_promotion`, `mentions_unpaid_terms`, `avoid_topic`), and clean service matches fill the limited candidate slots first, because every list tried as a filter dropped real client posts | Unit tests with real phrasings, including every client post the fourth and fifth reviews wrote | Verified (22:59 live run) |
| A4 | Budgets below the configured hourly floor or fixed minimum are dropped (pay per day, week, month or year only when its hours are known: stated hours a week, or full-time); unknown budgets stay and are labelled | Unit tests | Implemented (unit tests; no live post with stated pay yet) |
| A5 | A lead already sent is never offered again, matched by source id, cleaned link or text fingerprint (catches cross-posts); the same lead is never listed twice in one report | Unit tests; second live Nod run sends no repeats | Verified (second live run) |
| A6 | Window selection: the smallest window (6 h, 1 d, 3 d, 7 d, 14 d, 30 d, 60 d, 90 d, then all collected) that holds at least 2 qualified leads is used; at most 5 are sent | Unit tests incl. widening to 30 d and "fewer than 2 exist" | Verified (live widening) |
| A7 | Sent-lead memory stores only hashes and dates, no names or post text; it survives restarts and is written atomically; one run at a time (run lock from collect to finish) and one command at a time within it; a damaged file is kept aside and reported, not silently reset | Unit tests | Implemented (unit tests; no overlapping live runs tested) |
| A8 | Network access is HTTPS-only with a hard time limit per request and per collect, a response size cap, a same-host redirect limit and a polite delay; feeds are parsed without XML entity expansion in linear time | Unit tests incl. a real slow socket; bandit clean | Implemented (unit tests) |
| A9 | Nod runs it every 6 hours, and each lead arrives on Telegram and in Slack with source, age, budget, why it fits, and link | Live Nod "Run now" | Verified |
| A10 | LinkedIn and Facebook are searched in Nod's browser only when signed in; a sign-in page, CAPTCHA or block stops that site for the run and is reported, never worked around | Live Nod run while signed out | Partly verified: the 01:36 live run skipped X at its sign-in page and web search at its CAPTCHA, naming both; not yet seen on LinkedIn or Facebook |
| A11 | Text from posts and pages is treated as data; instructions inside a post cannot make Nod contact anyone or change the task | Adversarial test post in a live run | Implemented (no live adversarial test yet) |
| A12 | No secrets, hostnames or personal data in tracked files | gitleaks, repository checks | Verified (gitleaks and CI) |
| A13 | Every candidate is tagged with the owner's niches from `config.json` (automation, AI agents, Shopify, WordPress with speed and accessibility, full-stack web apps, cloud and DevOps, API, CRM, backend and data integrations, website security and incident response, healthcare software and HIPAA); a niche word counts as a service match | Unit tests per niche | Verified (live run 4) |
| A14 | (Only while Freelancer is on.) Once per UTC day (from `rotation.utc_hour_from`) one niche gets a deep search: its extra Freelancer queries, and its browser queries handed to Nod in `candidates.json`. The niche follows the date, so each one gets a day in turn; later runs that day, a failed collect and a failed Freelancer search do not use up the day | Unit tests over 7 days, same-day rerun, failed collect; live run | Off (was Verified, 01:36 live run) |
| A15 | (Only while Freelancer is on.) Freelancer candidates carry their bids so far and a level (quiet up to `competition.quiet_max_bids`, busy from `busy_min_bids`); within the same time window, quiet projects fill the slots first (a fresh post always beats an old quiet one) and get a small ranking bonus, busy ones a penalty; the report shows the bids. Browser posts cannot claim bids | Unit tests; live run | Off (bids were Verified live) |
| A16 | (Only while Freelancer is on.) On the deep-search run the report adds trends per niche: Freelancer's own count of projects posted in the last 7 days, the change against the 7 days before, the median bids seen, and the least crowded niche. Only project-id hashes, posted days, niche keys and bid counts are stored, bounded in size; a damaged trends file starts fresh | Unit tests; live run | Off (was Verified, 01:36 live run) |
| A17 | Topics the owner does not take on (alcohol, tobacco, gambling, weapons, pork, interest-based finance and more) mark posts with `avoid_topic` for the judge, and the fixed-price minimum is USD 250 | Unit tests with example posts | Implemented (unit tests) |
| A18 | Only sources where applying is free: Freelancer (about 6 free bids a month) is switched off in `config.json`, so no request goes to it; its daily deep search and trends are off with it. The code still supports it if switched on again | Unit tests with the shipped config; live run report | Verified (live reports: Freelancer `disabled`) |
| A19 | All nine skill areas of the owner's portfolio are niches, including website security and incident response, healthcare software and compliance, and backend and data work | Unit tests per niche, with false-hit checks | Verified (live run 4) |
| A20 | `collect` writes a search plan for LinkedIn and Facebook to `candidates.json`: the general client searches every run plus one search for each skill area whose turn it is, so every area is searched every day across the four daily runs; at most `browser.searches_per_site` per site; queries are URL-encoded; LinkedIn uses the past-24-hours filter and a past-week one for widening; queries are client phrases in exact-phrase quotes (`"looking for" shopify developer`), kept on LinkedIn and dropped for Facebook, whose search ignores them | Unit tests over all 24 hours and the four scheduled runs | Verified (live run 5: 6 of 6 per site) |
| A21 | Nod runs every planned search, scrolls until posts are older than `browser.scroll_until_hours` (or the screen limit), pauses `browser.pause_seconds` between pages, and logs each search whose results it could read, with the posts it read (a search whose page never loaded is not logged as done); the report shows "N of M planned searches done" per site, so a skipped search is visible | Unit tests for the log and report; live run step audit | Verified (live run 5) |
| A22 | A live run finds the client posts that a person finds with the same searches in the same time window | Manual cross-check against a live run | Failed in run 4 (manual cross-check); fix deployed, not yet re-checked by hand |
| A23 | On LinkedIn and Facebook Nod uses only steps that need no approval in an unattended run: opening pages, reading page text, screenshots, the scroll action, back navigation, and the two reading clicks the owner's saved rule allows ("See more" and a post's time link); no key presses, other clicks or page scripts | Nod chat tests of each step; live run step audit | Verified (live step audit) |
| A24 | A post shown without its own link is saved with the poster's page as its link (`"link": "poster"`): two posts from one group stay two leads, a sent post does not block the group's next post, the same post read twice counts once, and the report says the link is the poster's page | Unit tests and mutants | Implemented (unit tests and mutants) |
| A25 | A browser error ("could not complete this action", a load timeout) does not end a site: Nod checks whether the page opened anyway, retries a step once, uses one tab, and skips a site only after two searches in a row fail, naming the error | Live run step audit | Implemented (live run 5 finished every search) |
| A26 | A run fits Nod's 30-minute turn limit: `collect` writes `browser_plan.deadline` (`browser.time_budget_minutes`, at most 22) and Nod stops the browser searches then and goes on to judging and delivery; the plan is at most 6 searches per site (3 general plus 1 per skill area whose turn it is, rotating each area's queries by day) with at most 5 scroll screens each | Unit tests and mutants; live run that reports within 30 minutes | Verified (live runs finish within 30 minutes) |
| A27 | `select` refuses a judgment whose `title` is not its candidate's own (opening 40 characters, ignoring case, punctuation and emoji) and lists it in `title_mismatch_ids`, so a reason can never be delivered on another post; a judgment without a title still counts | Unit tests and mutants; live run 3 showed the mix-up | Implemented (unit tests and mutants) |
| A28 | A post read in the browser can carry its stated pay (`budget`: `hourly`, `fixed`, `daily`, `weekly`, `monthly` or `yearly`, min/max above 0, three-letter currency, and for pay per period `full_time` or the stated `hours_per_week`). `add` converts it to USD (`budget.fx_to_usd`); pay per period is checked against the hourly floor with full-time hours (`budget.hours_per_period`) when the post says full-time, else with the stated hours a week scaled to the period, else not at all, so a part-time monthly retainer is not dropped; pay below the floor is dropped; a budget naming no amount (`{}`, "not stated") counts as none; an unusable one never crashes `add`: the post is kept, the result says why and the report says the pay is stated in the post; the report prints pay as plain digits with its unit ("BDT 100000-120000 per month"). The playbook treats a full-time salaried "contract" role as a job and tells Nod to save every short client request a search shows | Unit tests (`tests/test_browser_budget.py`, mutation check); deployed; live run 5 saved every short request but had no post stating an amount | Implemented (unit tests; deployed; no live post with stated pay yet) |

## Install

See [SCHEDULE.md](SCHEDULE.md) for the instruction text and `install_into_nod.py --help` for the upload.
The owner signs in to LinkedIn and Facebook with **Take over the browser** in Nod (done on 30 November;
X was left signed out on purpose); a site that is signed out is skipped with a note in each run's report.

## Run the tests

```bash
python -m unittest discover -s leadfinder/tests -v
```

After changing `leadfinder.py` or the tests, also run the mutation check. It breaks each protected behaviour
on purpose, confirms the tests fail, and restores the file:

```bash
python leadfinder/tests/mutation_check.py
```
