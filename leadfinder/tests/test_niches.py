"""Niches, daily deep search, bid counts and trends. Synthetic data only; no network."""

from __future__ import annotations

import json
import sys
import time
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_leadfinder import HOUR, NOW, Base, FakeClient, freelancer_body, iso, project, routes

import leadfinder as lf

DAY = 24 * HOUR
FREELANCER = "https://www.freelancer.com/api/projects/0.1/projects/active/"


def item(title, text="", **extra):
    return {"id": "s:1", "source": "s", "url": "https://x.example/1", "title": title, "text": text,
            "posted_at": iso(1), "budget": None, **extra}


class CountingClient(FakeClient):
    """Freelancer searches answer with the given projects; count requests (limit 1) answer with a total."""

    def __init__(self, routes, totals=None, projects=None):
        super().__init__(routes)
        self.totals = totals or {}
        self.projects = projects

    def get(self, url, params=None):
        if url.startswith(FREELANCER) and params:
            self.calls.append((url, params))
            if params.get("limit") == 1:
                total = self.totals.get(params["query"], 0)
                if isinstance(total, Exception):
                    raise total
                return json.dumps({"status": "success", "result": {"projects": [], "total_count": total}}).encode()
            return json.dumps(freelancer_body(self.projects or [])).encode()
        return super().get(url, params)


def with_bids(p, bids):
    return {**p, "bid_stats": {"bid_count": bids, "bid_avg": 100.0}}


class NicheConfigTests(Base):
    def raw(self):
        return json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))

    def test_owner_niches_load(self):
        self.assertEqual([n["key"] for n in self.cfg["_niches"]],
                         ["automation", "ai-agents", "shopify", "wordpress", "fullstack", "cloud-devops", "integrations",
                          "security", "healthcare"])
        self.assertEqual(self.cfg["budget"]["fixed_min_usd"], 250)

    def test_bad_niche_config_is_rejected(self):
        breakers = [
            lambda c: c.update(niches=[]),
            lambda c: c["niches"].append(dict(c["niches"][0])),                 # duplicate key
            lambda c: c["niches"][0].update(key="Bad Key"),
            lambda c: c["niches"][0].update(match=[]),
            lambda c: c["niches"][0].update(deep_queries=["ok", ""]),
            lambda c: c["niches"][0].update(count_query=" "),
            lambda c: c["niches"][0].update(match=["(unclosed"]),
            lambda c: c["rotation"].update(utc_hour_from=24),
            lambda c: c["rotation"].update(enabled="yes"),
            lambda c: c["competition"].update(quiet_max_bids=200),
            lambda c: c["trends"].update(window_days=0),
            lambda c: c["trends"].update(keep_days=10),
            lambda c: c["trends"].update(enabled=1),
            lambda c: c.pop("competition"),
            lambda c: c["trends"].update(window_days=7.5, bid_keep_days=8),     # whole days only
            lambda c: (c["trends"].update(enabled=True), c["rotation"].update(enabled=False)),  # trends need it
        ]
        for n, breaker in enumerate(breakers):
            raw = self.raw()
            breaker(raw)
            with self.subTest(n), self.assertRaises(lf.InputError):
                lf.load_config(self.write("bad.json", raw))


class NicheTaggingTests(Base):
    def test_posts_are_tagged_with_the_owner_niches(self):
        cases = {
            "Need a Shopify Hydrogen storefront": ["shopify"],
            "Terraform and Docker setup on AWS": ["cloud-devops"],
            "Fix WCAG issues on our WordPress site": ["wordpress"],
            "RAG chatbot for our support docs": ["ai-agents"],
            "Connect HubSpot CRM with our webhooks": ["integrations"],
            "n8n workflow to sync Airtable": ["automation"],
            "Next.js SaaS MVP with Stripe": ["fullstack"],
        }
        for title, expected in cases.items():
            post = lf.add_signals(self.cfg, item(title))
            for key in expected:
                self.assertIn(key, post["niches"], title)
            self.assertTrue(post["service_match"], title)

    def test_everyday_words_do_not_tag_a_niche(self):  # review: false hits raised slot priority and medians
        for title in ["Claude from Paris needs a logo", "Label for our liquid soap brand", "Hydrogen fuel cell report",
                      "Accessibility ramp for our shop", "Engraving on a hip flask"]:
            self.assertEqual(lf.add_signals(self.cfg, item(title))["niches"], [], title)
        for title, key in [("Claude API agent for support", "ai-agents"), ("Shopify Liquid theme edits", "shopify"),
                           ("Fix accessibility issues on our site", "wordpress"), ("Flask API backend", "fullstack")]:
            self.assertIn(key, lf.add_signals(self.cfg, item(title))["niches"], title)

    def test_a_niche_word_counts_as_a_service_match(self):
        post = lf.add_signals(self.cfg, item("Kubernetes cluster upgrade", "Contract, 2 weeks"))
        self.assertEqual(post["niches"], ["cloud-devops"])
        self.assertTrue(post["service_match"])
        self.assertFalse(lf.add_signals(self.cfg, item("Logo for a bakery"))["service_match"])

    def test_avoided_topics_are_flagged_not_dropped(self):
        for title in ["Website for our craft brewery", "Shopify store for a vape shop", "Sportsbook betting app",
                      "Payday loans landing page", "Liquor store delivery app", "Firearms dealer website",
                      "Online casino affiliate site", "Pork sausage shop on WooCommerce"]:
            post = item(title)
            self.assertIsNone(lf.drop_reason(self.cfg, post, NOW), title)
            self.assertTrue(lf.add_signals(self.cfg, post)["avoid_topic"], title)
        self.assertFalse(lf.add_signals(self.cfg, item("Booking site for a family restaurant"))["avoid_topic"])

    def test_playbook_names_the_avoided_topics_and_new_fields(self):
        playbook = (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8")
        for word in ["does not take on", "alcohol", "rotation", "browser_queries", "`bids`", "`competition`", "rules.niches"]:
            self.assertIn(word, playbook)
        self.assertNotIn(" his ", playbook)


class BidTests(Base):
    def test_bid_count_is_read_only_when_valid(self):
        self.assertEqual(lf.bid_count({"bid_stats": {"bid_count": 7}}), 7)
        for bad in [{}, {"bid_stats": None}, {"bid_stats": {"bid_count": True}}, {"bid_stats": {"bid_count": -1}},
                    {"bid_stats": {"bid_count": "7"}}, {"bid_stats": {"bid_count": 7.0}}, {"bid_stats": [1]}]:
            self.assertIsNone(lf.bid_count(bad), bad)

    def test_competition_levels(self):
        quiet, busy = self.cfg["competition"]["quiet_max_bids"], self.cfg["competition"]["busy_min_bids"]
        self.assertEqual((quiet, busy), (30, 150))  # from the live bid data of 2026-11-30
        self.assertEqual([lf.competition(self.cfg, b) for b in (None, 0, quiet, quiet + 1, busy - 1, busy, True)],
                         ["unknown", "quiet", "quiet", "normal", "normal", "busy", "unknown"])

    def test_collect_keeps_bids_on_freelancer_candidates(self):
        override = {self.cfg["sources"]["freelancer"]["endpoint"]: freelancer_body([
            with_bids(project(1, "Build n8n workflow for CRM", 2), 3),
            with_bids(project(5, "Shopify app for bundles", 3), 155)])}
        self.collect(**override)
        cands = {c["id"]: c for c in self.state.candidates()["candidates"]}
        self.assertEqual((cands["freelancer:1"]["bids"], cands["freelancer:1"]["competition"]), (3, "quiet"))
        self.assertEqual((cands["freelancer:5"]["bids"], cands["freelancer:5"]["competition"]), (155, "busy"))
        forum = next(c for c in cands.values() if c["source"].startswith("forum-"))
        self.assertEqual((forum["bids"], forum["competition"]), (None, "unknown"))

    def test_browser_posts_cannot_claim_bids(self):
        self.collect()
        path = self.write("posts.json", [{"source": "reddit", "url": "https://r.example/p/9", "title": "Need n8n help",
                                          "text": "paid", "posted_at": iso(2), "bids": 0, "competition": "quiet"}])
        lf.cmd_add(self.cfg, self.state, path, NOW)
        added = next(c for c in self.state.candidates()["candidates"] if c["source"] == "reddit")
        self.assertEqual((added["bids"], added["competition"]), (None, "unknown"))

    def test_quiet_projects_rank_above_busy_ones(self):
        def lead(n, score, level, age=1.0):
            return {"id": f"s:{n}", "score": score, "competition": level, "age_hours": age}

        _, picked = lf.choose(self.cfg, [lead(1, 8, "busy"), lead(2, 8, "quiet"), lead(3, 8, "normal"),
                                         lead(4, 9, "busy", age=0.5)])
        # quiet 8 -> 9; busy 9 -> 8 ties normal 8 and wins as the newer post; busy 8 -> 7
        self.assertEqual([p["id"] for p in picked], ["s:2", "s:4", "s:3", "s:1"])
        _, picked = lf.choose(self.cfg, [lead(1, 10, "normal"), lead(2, 8, "quiet")])
        self.assertEqual([p["id"] for p in picked], ["s:1", "s:2"])  # the bonus does not beat a clearly better lead

    def test_slots_prefer_today_niche_then_quiet(self):
        def cand(n, age, niches, level):
            return {"id": f"s:{n}", "source": "s", "age_hours": age, "service_match": True, "niches": niches,
                    "competition": level}

        items = [cand(1, 1, ["fullstack"], "quiet"), cand(2, 5, ["shopify"], "busy"),
                 cand(3, 4, ["shopify"], "quiet"), cand(4, 2, ["fullstack"], "busy")]
        self.assertEqual([i["id"] for i in lf.fair_share(items, 10, 10, "shopify")], ["s:3", "s:2", "s:1", "s:4"])
        self.assertEqual([i["id"] for i in lf.fair_share(items, 10, 10)], ["s:1", "s:3", "s:4", "s:2"])

    def test_fresh_posts_keep_their_slots_over_old_quiet_ones(self):  # review F1
        def cand(n, age, level, niches=()):
            return {"id": f"s:{n}", "source": "freelancer", "age_hours": age, "service_match": True,
                    "niches": list(niches), "competition": level}

        fresh = [cand(n, 1 + n * 0.3, "normal") for n in range(15)]
        old_quiet = [cand(100 + n, 200 + n * 40, "quiet", ["shopify"]) for n in range(25)]
        kept = lf.fair_share(old_quiet + fresh, 25, 80, "shopify", self.cfg["windows_hours"])
        self.assertEqual({k["id"] for k in kept[:15]}, {f["id"] for f in fresh})
        # inside one window, niche and quiet still come first
        same = [cand(1, 2, "busy"), cand(2, 3, "quiet"), cand(3, 4, "normal", ["shopify"])]
        self.assertEqual([k["id"] for k in lf.fair_share(same, 10, 10, "shopify", self.cfg["windows_hours"])],
                         ["s:3", "s:2", "s:1"])

    def test_collect_ranks_by_window_first(self):
        # fresh but normal (80 bids) vs 300 hours old and quiet (1 bid): only the time window puts the fresh one first
        projects = [with_bids(project(1, "Shopify app build", 1), 80), with_bids(project(2, "Shopify theme work", 300), 1)]
        self.cfg["max_candidates_per_source"] = 1
        self.collect(**{self.cfg["sources"]["freelancer"]["endpoint"]: freelancer_body(projects)})
        ids = [c["id"] for c in self.state.candidates()["candidates"] if c["source"] == "freelancer"]
        self.assertEqual(ids, ["freelancer:1"])

    def test_report_shows_bids_and_level(self):
        lead = {"title": "Shopify app", "source": "freelancer", "age_hours": 2, "budget": None, "reason": "fits",
                "url": "https://x.example/1"}
        text = lf.format_report([{**lead, "bids": 4, "competition": "quiet"}, {**lead, "bids": 22, "competition": "normal"},
                                 {**lead, "bids": 60, "competition": "busy"}, lead], "6h", 4, {}, [], 2, 6)
        self.assertIn("| Bids so far: 4 (quiet)", text)
        self.assertIn("| Bids so far: 22\n", text)
        self.assertIn("| Bids so far: 60 (busy)", text)
        self.assertEqual(text.count("Bids so far"), 3)


class RotationTests(Base):
    def collect_at(self, now, client=None):
        client = client or CountingClient(routes(self.cfg))
        return lf.cmd_collect(self.cfg, self.state, client, now), client

    def deep_queries(self, client):
        defaults = set(self.cfg["sources"]["freelancer"]["queries"])
        return [p["query"] for url, p in client.calls
                if url.startswith(FREELANCER) and p and p.get("limit") != 1 and p["query"] not in defaults]

    def test_each_niche_gets_one_day_in_turn(self):
        keys = []
        for day in range(len(self.cfg["_niches"])):
            self.state = lf.State(self.dir / f"state{day}")
            keys.append(lf.todays_niche(self.cfg, self.state, NOW + day * DAY)["key"])
        self.assertEqual(sorted(keys), sorted(n["key"] for n in self.cfg["_niches"]))

    def test_deep_search_runs_once_a_day(self):
        out, client = self.collect_at(NOW)
        niche = lf.todays_niche(self.cfg, lf.State(self.dir / "fresh"), NOW)
        self.assertEqual(out["deep_search"], niche["name"])
        self.assertEqual(sorted(self.deep_queries(client)),
                         sorted(q for q in niche["deep_queries"] if q not in self.cfg["sources"]["freelancer"]["queries"]))
        data = self.state.candidates()
        self.assertEqual(data["rotation"], {"niche": niche["key"], "name": niche["name"],
                                            "browser_queries": niche["browser_queries"]})
        out, client = self.collect_at(NOW + 6 * HOUR)  # later run, same UTC day
        self.assertIsNone(out["deep_search"])
        self.assertEqual(self.deep_queries(client), [])
        self.assertIsNone(self.state.candidates()["rotation"])
        out, _ = self.collect_at(NOW + DAY)  # next day
        self.assertIsNotNone(out["deep_search"])

    def test_rotation_waits_for_the_configured_hour_and_can_be_switched_off(self):
        hour = time.gmtime(NOW).tm_hour
        self.cfg["rotation"]["utc_hour_from"] = hour + 1
        self.assertIsNone(lf.todays_niche(self.cfg, self.state, NOW))
        self.assertIsNotNone(lf.todays_niche(self.cfg, self.state, NOW + HOUR))
        self.cfg["rotation"]["utc_hour_from"] = 0
        self.cfg["rotation"]["enabled"] = False
        self.assertIsNone(lf.todays_niche(self.cfg, self.state, NOW))

    def test_damaged_rotation_file_only_repeats_the_deep_search(self):
        (self.state.dir / "rotation.json").write_text("{broken", encoding="utf-8")
        self.assertIsNotNone(lf.todays_niche(self.cfg, self.state, NOW))
        out, _ = self.collect_at(NOW)
        self.assertTrue(out["ok"])
        self.assertIsNone(lf.todays_niche(self.cfg, self.state, NOW + HOUR))

    def test_failed_collect_does_not_use_up_the_day(self):
        class Boom(CountingClient):
            def get(self, url, params=None):
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.collect_at(NOW, Boom(routes(self.cfg)))
        self.assertIsNotNone(lf.todays_niche(self.cfg, self.state, NOW))

    def test_a_failed_freelancer_search_does_not_use_up_the_day(self):  # review F3
        client = FakeClient(routes(self.cfg, **{FREELANCER: ValueError("HTTP 429")}))
        out = lf.cmd_collect(self.cfg, self.state, client, NOW)
        self.assertEqual(out["sources"]["freelancer"]["status"], "error")
        self.assertIsNotNone(lf.todays_niche(self.cfg, self.state, NOW + HOUR))  # the next run tries again
        self.cfg["sources"]["freelancer"]["enabled"] = False
        lf.cmd_collect(self.cfg, self.state, CountingClient(routes(self.cfg)), NOW + HOUR)
        self.assertIsNone(lf.todays_niche(self.cfg, self.state, NOW + 2 * HOUR))  # nothing to retry when it is off

    def test_playbook_failure_note_says_skipped(self):  # review F5
        self.assertIn('"Deep search skipped: <rotation.name> (<reason>)"',
                      (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8"))

    def test_report_names_the_deep_search(self):
        text = lf.format_report([], "6h", 0, {}, [], 2, 6, rotation={"name": "Shopify <!here>"}, trends=None)
        self.assertIn("Deep search today: Shopify", text)
        self.assertNotIn("<!here>", text)


class TrendTests(Base):
    def collect_at(self, now, totals, projects=None):
        client = CountingClient(routes(self.cfg), totals, projects)
        lf.cmd_collect(self.cfg, self.state, client, now)
        return client

    def totals(self, base):
        return {n["count_query"]: base + i for i, n in enumerate(self.cfg["_niches"])}

    def test_counts_once_a_day_with_the_deep_search(self):
        client = self.collect_at(NOW, self.totals(100))
        counts = [p for url, p in client.calls if url.startswith(FREELANCER) and p and p.get("limit") == 1]
        self.assertEqual(len(counts), len(self.cfg["_niches"]))
        self.assertTrue(all(p["from_time"] == int(NOW - 7 * DAY) for p in counts))
        day = lf.utc_day(NOW).isoformat()
        self.assertEqual(self.state.trends()["counts"][day]["shopify"], 102)
        client = self.collect_at(NOW + HOUR, self.totals(500))  # same day: no new counts
        self.assertFalse([p for url, p in client.calls if p and p.get("limit") == 1])
        self.assertEqual(self.state.trends()["counts"][day]["shopify"], 102)

    def test_report_lists_niches_with_change_and_least_crowded(self):
        week_ago = (lf.utc_day(NOW) - timedelta(days=7)).isoformat()
        self.state.save_trends({"counts": {week_ago: {"shopify": 90}}, "bids": {}})
        projects = [with_bids(project(100 + n, f"Shopify app {n}", 2), 30 + n) for n in range(5)]
        projects += [with_bids(project(200 + n, f"Terraform on AWS {n}", 3), 2 + n) for n in range(5)]
        self.collect_at(NOW, self.totals(100), projects)
        lines = self.state.candidates()["trends"]
        self.assertTrue(lines[0].startswith("Trends for your niches"))
        self.assertIn("- Shopify (themes, apps, Hydrogen): 102 projects, +12 vs the 7 days before, median 32 bids", lines)
        self.assertEqual(lines[1].split(":")[0], "- " + self.cfg["_niches"][-1]["name"])  # highest count first
        self.assertEqual(lines[-1], "Least crowded now: Cloud and DevOps (AWS, GCP, Terraform, Docker) (median 4 bids)")
        path = self.write("judged.json", [])
        text = lf.cmd_select(self.cfg, self.state, path)["report"]
        self.assertIn("Least crowded now: Cloud and DevOps", text)

    def test_a_failed_count_is_shown_as_not_available(self):
        totals = self.totals(10)
        totals["shopify"] = ValueError("HTTP 500")
        self.collect_at(NOW, totals)
        self.assertIsNone(self.state.trends()["counts"][lf.utc_day(NOW).isoformat()]["shopify"])
        self.assertIn("- Shopify (themes, apps, Hydrogen): count not available", self.state.candidates()["trends"])

    def test_counts_respect_the_collect_time_limit(self):
        client = CountingClient(routes(self.cfg), self.totals(10))
        client.stop_at = time.monotonic() - 1
        self.assertEqual(set(lf.count_niches(client, self.cfg, NOW).values()), {None})
        self.assertEqual(client.calls, [])

    def test_no_counts_when_freelancer_is_off(self):
        self.cfg["sources"]["freelancer"]["enabled"] = False
        client = self.collect_at(NOW, self.totals(10))
        self.assertFalse([u for u, _ in client.calls if u.startswith(FREELANCER)])
        self.assertEqual(self.state.candidates()["trends"], [])

    def test_bid_history_keeps_hashes_only_and_is_bounded(self):
        self.cfg["trends"]["max_bid_posts"] = 3
        old = (lf.utc_day(NOW) - timedelta(days=30)).isoformat()
        trends = {"counts": {}, "bids": {"old": [old, ["shopify"], 5], "junk": "x", "bad": [old, "x", True]}}
        items = [{"id": f"freelancer:{n}", "posted_at": iso(n * 24), "niches": ["shopify"], "bids": n} for n in range(5)]
        items.append({"id": "rss-x:1", "posted_at": iso(1), "niches": [], "bids": None})
        lf.update_bid_history(self.cfg, trends, items, NOW)
        self.assertEqual(len(trends["bids"]), 3)
        self.assertEqual(sorted(v[2] for v in trends["bids"].values()), [0, 1, 2])  # newest kept
        self.assertNotIn(lf.digest("rss-x:1"), trends["bids"])
        self.assertTrue(all(len(k) == len(lf.digest("x")) for k in trends["bids"]))

    def test_bid_history_forgets_posts_older_than_bid_keep_days(self):
        keep = int(self.cfg["trends"]["bid_keep_days"])
        old = (lf.utc_day(NOW) - timedelta(days=keep + 1)).isoformat()
        recent = (lf.utc_day(NOW) - timedelta(days=keep - 1)).isoformat()
        trends = {"counts": {}, "bids": {"old": [old, ["shopify"], 5], "recent": [recent, ["shopify"], 6]}}
        lf.update_bid_history(self.cfg, trends, [], NOW)
        self.assertEqual(trends["bids"], {"recent": [recent, ["shopify"], 6]})

    def test_damaged_trends_file_starts_fresh(self):
        (self.state.dir / "trends.json").write_text("[1, 2", encoding="utf-8")
        self.collect_at(NOW, self.totals(10))
        self.assertIn(lf.utc_day(NOW).isoformat(), self.state.trends()["counts"])

    def test_no_lines_without_data_and_trend_text_is_neutralised(self):
        self.assertEqual(lf.trend_lines(self.cfg, {"counts": {}, "bids": {}}, NOW), [])
        text = lf.format_report([], "6h", 0, {}, [], 2, 6, trends=["- <@U1> @channel 5 projects"])
        self.assertNotIn("<@U1>", text)
        self.assertNotIn("@channel", text)
