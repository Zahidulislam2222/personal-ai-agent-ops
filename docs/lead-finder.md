# Lead Finder: Client Project Leads Every 6 Hours

## Summary

Every 6 hours the agent looks for new posts by clients who want to hire for project work (automation and
n8n workflows, AI agents, websites, web apps, WordPress, software) and sends the owner up to 5 new,
relevant leads on Telegram and Slack, widening the time window only when nothing qualified (since 5 December 2026; before, until it had 2). It only reads and reports: it never messages, applies to or contacts
anyone. The job runs inside Nod as a recurring schedule; the code and instructions are in
[`leadfinder/`](../leadfinder/).

| Capability | Status |
|---|---|
| Recurring run every 6 hours on the server (00:00, 06:00, 12:00, 18:00 owner time) | Verified: scheduled runs started on time on 29 November 18:00 and 30 November 00:00, 12:00 and 18:00 UTC (see [testing.md](testing.md#lead-finder)) |
| Free API and feed sources: n8n and Make forums, Hacker News, WordPress Jobs, Himalayas (the Bubble forum was removed on 1 December: Bubble is outside the owner's stack) | Verified: runs inside Nod (18:14 and 18:44 UTC) listed all of them as checked |
| Freelancer.com off (30 November): the owner wants only sources where applying is free; Freelancer gives about 6 free bids a month. The code still supports it | Verified: deployed 30 November; `collect` in the live runs since reports Freelancer as `disabled` and no Freelancer lead was sent |
| LinkedIn and Facebook search plan: every run 3 general client searches plus 1 search for each of the 2 or 3 skill areas whose turn it is (all 9 areas every day, each area's two searches taking turns by day), 5 or 6 searches per site, scrolling until posts are 24 hours old (at most 5 screens), a 16-minute browser deadline so a run ends within Nod's 30-minute limit, 10 to 20 second pauses, and a report line "N of M planned searches done" per site. Searches are client phrases: in exact-phrase quotes on LinkedIn (`"looking for" shopify developer`), plain words on Facebook, whose search ignores quotes | Verified: deployed 30 November (exact-phrase version, browser-error retries, a 16-minute deadline); live run 5 (22:45 UTC) did 6 of 6 searches per site and read 74 posts. Runs before the browser memory fix (19:36) mostly failed to read the pages, see [testing.md](testing.md#lead-finder) |
| Browser sources: LinkedIn, Facebook, X, Reddit, Craigslist New York, web search | LinkedIn and Facebook: Verified signed in; live run 5 delivered 3 LinkedIn and 2 Facebook leads after the browser got 4 GB (it ran out of memory at 2 GB). X: not used (owner decision). Reddit: blocked by the network policy; web search: bot challenge; Craigslist: often past the deadline; each is skipped and named in the report |
| AI judging of each candidate (client hiring, service fit, budget floor, scam signs) | Implemented; there is no labelled accuracy test yet. Live run 4 (2026-11-30) delivered a full-time BDT monthly salary (about USD 6 an hour) as "budget not stated"; posts read in the browser now carry their stated pay, `add` drops pay below the floor (pay per period only when stated hours a week are known; since 1 December a post marked full-time is dropped as a job), and the playbook treats salaried "contract" roles as jobs (deployed 2026-11-30 22:44; live run 5 had no post stating an amount, so the conversion is verified by unit tests only). Each judgment names its candidate's title, and `select` refuses one whose title does not match its id (unit tests; added after live run 3 put reasons on the wrong posts) |
| Smallest time window with at least 2 leads (6 h, then 1, 3, 7 and 14 days; up to 90 days before 1 December; at least 1 since 5 December, with free slots for older qualified leads) | Verified: live runs widened when the last 6 hours had too few leads (24 hours in the 01:36 run and 30 days in run 3 and the 18:00 run on 30 November); run 5 found 5 in 6 hours |
| No lead sent twice (source id, cleaned link, body fingerprint) | Verified: a second live run sent 5 different leads (see [testing.md](testing.md#lead-finder)) |
| One run at a time (run id from `collect` to `finish`) | Implemented: unit tests cover the lock; the 19:22 UTC live run carried the run id through `add`, `select`, `mark-sent` and `finish`. Two overlapping runs have not been tested on the live server |
| Fourth- and fifth-review changes: only bracket tags drop and the rest become signals for the judge, one broken forum, feed or query no longer loses the source, a second `select` keeps the first pass and its notes, stuck-run recovery through `status`, cancellation of abandoned requests, bounded text cleaning | Verified: deployed 22:58 UTC with byte-identical files; the 22:59 live run used it end to end, and the word signals marked 6 self-promotion posts and 1 commission-only post, none of which the judge selected (see [testing.md](testing.md#lead-finder)) |
| Your niches tag every post: the 7 from 30 November 01:36 (automation, AI agents, Shopify, WordPress with speed and accessibility, full-stack web apps, cloud and DevOps, API and CRM integrations) plus website security and incident response, healthcare software and HIPAA, and backend and data work (all 9 portfolio skill areas) | The 7: Verified (deployed 01:36 UTC, used in the 01:36 live run). The 9: Verified (deployed 30 November; live run 4 searched the "Website security and incident response" area) |
| Daily deep search: one niche a day, in turn, with narrower searches on Freelancer and in Nod's browser | Off with Freelancer (deployed 30 November); it was Verified for Freelancer in the 01:36 live run (AI agents day). Its browser part is replaced by the LinkedIn and Facebook search plan above |
| Less crowded first (only while Freelancer is on): Freelancer bids so far shown on each lead; quiet projects ranked up, busy ones down | Off since Freelancer was switched off. Before that: bids shown: Verified live. Levels: the deployed limits (quiet up to 10, busy from 40) made almost every project busy; limits set from live data (quiet up to 30, busy from 150) deployed 01:55 UTC with byte-identical files; their effect on rankings was not seen in a live run before Freelancer was switched off |
| Daily trends: projects per niche in the last 7 days, change against the week before, median bids, least crowded niche | Off with Freelancer, whose data they count (deployed 30 November); were Verified in the 01:36 live run |
| Topics the owner does not take on mark posts for the judge; fixed-price minimum USD 250 | Implemented: deployed 01:36; unit tests only (no such post seen live yet) |
| Owner feedback on delivered leads (1 December): no full-time roles (title or stated pay), no filled or closed posts, nothing outside the owner's stack (Bubble, Redpoint, IBM DB2), no recruiter or staffing contracts, nothing older than 14 days; Shopify stays | Implemented: deployed 1 December 12:38 UTC with byte-identical files (SHA-256), on the ChatGPT plan at no cost; unit tests and mutants; not yet seen in a live run |
| A mistyped command never loses leads (2 December): stray words after a command are ignored and reported, and leads a run selected but never marked as sent are offered again by the next run with their judgment | Implemented: deployed 2 December 10:42 UTC with byte-identical files (SHA-256) and the new schedule instruction, at no cost; unit tests and mutants; first live run 2 December 12:00 UTC: the model typed a garbled `add` ("schema" and repeated words, with `--note` options `add` does not take); it was refused (exit 2) and the model ran the corrected command 9 seconds later; 3 leads selected, marked and delivered, nothing left waiting. Carry-over itself not yet needed live |
| Owner's review of six runs (5 December): hard rejections in the playbook (bait or fake posts, personal or in-person work, work that breaks another site's terms, posts that cannot be answered from a page or are crowded); browser posts record `reach` and `comments`, and `add` drops `message_only`, `closed` and posts with more than 15 comments (forum topics count their replies); the report shows how to reach each lead, how many already replied and an optional proof per niche (`proof_by_niche`, empty until the owner fills it); a note saying a site needs sign-in, or a planned site where no search ran, puts a warning at the top of the report; a post saved with its poster's page is recognised again by that page plus its first 12 words (kept only as long as such a post can be collected); `min_leads` is 1 and free slots go to older qualified leads, best first, so a run never pads and never hides a stronger lead; the "need a website" search is gone | Implemented locally: 335 unit tests, mutants 267/267 (the last one after a stronger test, rechecked alone), fresh-context review SHIP WITH FIXES (4 minor: 3 fixed, 1 accepted trade-off); deployed 5 December 02:34 UTC (install message billed on Claude), byte-identical (SHA-256 from Nod's own status record; schedule instruction identical, revision 6); check run started 02:35 UTC (turn 2c1e5a8d), result not yet read; not yet seen in a finished live run |
| Delivery to Telegram | Verified |
| Delivery to Slack `#leads` | Verified from the 30 November 00:00 UTC scheduled run (report read back from the channel). Earlier: failed: `channel_not_found` in the 18:00-18:47 runs because `#leads` did not exist yet; the 19:22 run reported the Slack post as blocked by a safety check. `#leads` was created through Nod's Slack connection at 23:07 UTC. Refused once in live run 4 (30 November 19:45) while the ChatGPT plan was used up ("the trust check couldn't decide this action"); sent again in run 5 (22:57) |
| Read only on job and social sites | Implemented in three layers: the schedule instruction forbids applying, messaging, liking, following, connecting and submitting forms; a lasting rule in Nod's settings (30 November) says Nod must always ask the owner first before any of those on LinkedIn, Facebook, X, Reddit, Freelancer, Craigslist or any job site, so in a scheduled run (nobody to ask) such a step does not run; and Nod's trust check reviews every browser click that could send or submit. Verified for one signed-in run (12:00 UTC, 30 November): its activity record shows the browser only opened pages and waited, with no click, typing or form submit on any site. Chat tests (30 November) showed which reading steps run unattended: opening pages, page text, screenshots and scrolling need no approval; key presses, page scripts and clicks do. The owner then added one exception to the rule: on LinkedIn and Facebook, clicking "See more" and a post's time link (to read a whole post and get its link) needs no approval; tested, both then ran without asking |
| Resistance to instructions hidden in posts | Implemented (schedule limits, Nod's trust check, one-line report text with Slack mentions neutralised, link checks); no live adversarial test yet |

## How a run works

```mermaid
flowchart TD
  timer[Schedule every 6 h]:::accent --> collect[collect: free APIs and feeds]
  collect --> filter[Tag and budget filters, word signals,<br/>drop leads already sent]
  timer --> browser[Nod browser: LinkedIn and Facebook search plan,<br/>Reddit, Craigslist NY, web search]
  browser --> add[add: same filters and de-duplication]
  filter --> judge[Nod judges every candidate]
  add --> judge
  judge --> select[select: smallest window with a lead,<br/>at most 5, writes report.txt]
  select --> mark[mark-sent, finish]
  mark --> slack[Slack #leads]
  mark --> tg[Telegram and Nod]
```

1. `leadfinder.py collect` fetches the free sources over HTTPS (time limits per request and for the whole
   collect, size cap, polite delay), drops budgets below the floor and leads already sent, and writes a
   capped number of candidates per source, so one busy site cannot crowd out the rest. Word lists drop
   only posts whose title starts with a `[For Hire]`, `[For-Hire]`, `[Offer]` or `[Offering]` tag; every
   other post is marked with word signals for Nod's judge (service match, sounds like self-promotion,
   mentions unpaid terms, avoided topic), and clean service matches fill the candidate slots first.
   Every post is also tagged with the owner's niches. `collect` also writes the run's LinkedIn and Facebook
   search plan: the general client searches every run, plus one search for each skill area whose turn it
   is (the areas are shared out over the four daily runs, so each is searched every day). While Freelancer is
   switched on, its posts also carry their bids so far and one niche a day gets a Freelancer deep search
   with weekly trend lines. All limits and thresholds are in [`config.json`](../leadfinder/config.json).
2. Nod runs every planned LinkedIn and Facebook search, scrolling until posts are a day old with pauses
   between pages, plus a few pages on the other browser sources in [`PLAYBOOK.md`](../leadfinder/PLAYBOOK.md).
   It logs each search with the posts it read, and the report shows how many planned searches were done per
   site. A sign-in page, CAPTCHA, security check or block stops that site for the run; it is named in the
   report and never worked around.
3. Nod judges each candidate against written rules and gives qualified ones a score.
4. `select` picks the smallest time window that holds a qualified lead, fills free slots with older qualified
   leads (up to 5, best first)
   and writes the report and the selection; `mark-sent` records that selection; Nod posts the report to
   Slack, ends the run with `finish` and replies with it,
   which reaches the owner in Nod and on Telegram.

## Sources and their limits

| Source | Access | Notes |
|---|---|---|
| Freelancer.com | Public project API, no account | Switched off on 30 November (owner decision: only sources where applying is free; Freelancer gives about 6 free bids a month). One switch in `config.json` turns it back on. |
| n8n and Make community forums | Public Discourse JSON | n8n closes job posts at once and takes replies by message, so closed posts are kept |
| Hacker News | Algolia API | Monthly "Seeking freelancer" thread |
| WordPress Jobs | RSS | Parsed without an XML parser, so feed entities cannot expand |
| Himalayas | Public API | Only contract, freelance, part-time and temporary roles |
| LinkedIn, Facebook | Nod's browser, owner signed in (30 November) | No public search API. Read only: Nod opens search pages in the owner's own signed-in browser and reads them at a person's pace; it never posts, applies, messages, likes or follows. From the search plan: 5 or 6 searches per site per run (about 22 a day), each scrolled up to 5 screens, with 10 to 20 second pauses; no challenge solving: a site that shows a check or a block is skipped for that run. Search results show no post link without a click: Facebook posts get theirs from the time link, LinkedIn posts carry the author's page with `"link": "poster"`. The pages are heavy and the server's browser often reports a load timeout although the page opened |
| X | Not used | X refused the server's sign-in on 30 November, and a sample showed few client posts; the owner chose to skip it |
| Reddit, Craigslist New York | Nod's browser | Both block scripts; the browser may also be blocked, and then the site is skipped |
| Upwork, paid lead platforms | Not used | Owner decision: free platforms only |

## Privacy and safety

- Sent-lead memory (`state/seen.json`) holds source ids (such as a Freelancer project number), hashes of
  links and post bodies, and dates; no names, readable links or post text. Entries are kept for
  `retention_days`, which the helper requires to be longer than the largest window, so an old lead cannot
  return. Known trade-off: two different posts that open with the same 20 words count as one lead, because
  copies on other sites are often cut short and only their opening can be compared; these text keys expire
  after `text_key_retention_days` (longer than the largest window, shorter than the other keys).
- One run at a time: `collect` starts a run and prints its id, every later command must carry it, and
  `finish` ends it. A second run ("Run now" during a scheduled run) is refused, so two runs never share
  their candidate, report or selection files; a run that never finishes counts as abandoned after
  `lock.run_stale_seconds`. Within a run, one command at a time changes the files (an flock on Linux). If the file is ever damaged it is set aside
  and the job stops (exit 3) until the owner restores or deletes it, so it never silently starts over.
- Candidate files hold public post text for the current run only and are replaced every run.
- Text from websites and posts is treated as data. The schedule allows only reading, running the helper
  and posting the report to one Slack channel; anything else would need the owner's approval in Nod.
- The report is built by the helper from each post's title, link, budget and Nod's one-line reason. Each
  field is kept on one line, links with spaces, control characters or a hidden user part are rejected, and
  characters Slack would treat as links or mass mentions (`<`, `>`, `@channel`, `@here`, `@everyone`) are
  neutralised. Nod is instructed not to put e-mail addresses or phone numbers in its reason; titles and
  links are copied from the post as published.
- Leads are marked as sent before delivery, so a failed Slack post never causes repeats on Telegram.

## Cost

Since 4 December 2026 runs use Claude Opus 5.5 on the owner's Anthropic API key, billed per token: the first scheduled run on Claude (5 December, 00:00 UTC) took about 5 minutes, delivered 1 lead and cost USD 1.13 with LinkedIn and Facebook signed out, so it browsed less than a full run.
Before that, runs used the owner's ChatGPT plan while its allowance lasted (about 440,000 input tokens of plan allowance
per run; four runs a day use a large share of it); a run on the plan costs nothing extra (live run 5: 0).
When the plan's usage limit is reached between model calls, Nod continues on its backup connection, billed per
token: USD 0.017 for the 19:22 run on 29 November, USD 0.028 for the 14:00 run on 30 November and USD 0.022
for live run 4 (Nod's activity record). When the limit is reported in the middle of a reply, Nod ends that turn
instead of switching (seen once, cost 0). The backup key's credit limit caps that spend. Pause the schedule in Nod if no paid runs
should happen while the plan is used up. See [cloud-costs.md](cloud-costs.md).

## Operating it

| Task | How |
|---|---|
| Pause or run now | Nod → **Scheduled** → Lead finder |
| Sign in to LinkedIn, Facebook or X | Ask Nod to open the site, then **Take over the browser** and sign in |
| Change sources, words, windows or the budget floor | Edit `leadfinder/config.json`, run the tests, then `install_into_nod.py --update` |
| Change what Nod does each run | Edit `leadfinder/SCHEDULE.md` or `PLAYBOOK.md`, then `install_into_nod.py --update` |
| See what a run did | Nod → **Scheduled** → Lead finder → a run → **Show commands** |
