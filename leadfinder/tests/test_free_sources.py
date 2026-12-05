"""Free sources only, all nine skill areas, and the per-run LinkedIn/Facebook search plan. Synthetic data only."""

from __future__ import annotations

import json
import sys
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_leadfinder import NOW, Base, FakeClient, iso, routes

import leadfinder as lf

SHIPPED = HERE.parent / "config.json"


def at_utc_hour(hour: int) -> float:
    day = datetime.fromtimestamp(NOW, UTC).replace(hour=hour, minute=1, second=0, microsecond=0)
    return day.timestamp()


def post(n, hours=1, title="Need a developer for our CRM", source="linkedin"):
    return {"source": source, "url": f"https://www.linkedin.com/feed/update/{n}", "title": title,
            "text": "Project-based, remote. Budget to be discussed.", "posted_at": iso(hours)}


class ShippedConfigTests(Base):
    def setUp(self):
        super().setUp()
        self.shipped = lf.load_config(SHIPPED)

    def raw(self):
        return json.loads(SHIPPED.read_text(encoding="utf-8"))

    def test_freelancer_deep_search_and_trends_are_off(self):
        self.assertFalse(self.shipped["sources"]["freelancer"]["enabled"])
        self.assertFalse(self.shipped["rotation"]["enabled"])
        self.assertFalse(self.shipped["trends"]["enabled"])

    def test_collect_with_shipped_config_never_calls_freelancer(self):
        client = FakeClient(routes(self.shipped))
        out = lf.cmd_collect(self.shipped, self.state, client, NOW)
        self.assertEqual(out["sources"]["freelancer"], {"status": "disabled"})
        self.assertFalse([u for u, _ in client.calls if "freelancer.com" in u])
        self.assertIsNone(out["deep_search"])
        self.assertTrue(all(c["source"] != "freelancer" for c in self.state.candidates()["candidates"]))

    def test_all_nine_portfolio_skill_areas_are_niches(self):
        names = " ".join(n["name"] for n in self.shipped["_niches"]).lower()
        for area in ("automation", "ai agents", "shopify", "wordpress", "accessibility", "full-stack", "cloud",
                     "devops", "backend", "data", "security", "incident response", "healthcare", "hipaa"):
            self.assertIn(area, names)
        self.assertEqual(len(self.shipped["_niches"]), 9)

    def test_linkedin_gets_exact_phrases_and_facebook_plain_words(self):
        # Hand-checked 30 November: on LinkedIn "looking for" shopify developer found client posts, plain words
        # mostly freelancers advertising; Facebook search ignores quotes and does not understand OR.
        b = self.shipped["browser"]
        sites = {s["name"]: s["exact_phrases"] for s in b["social_sites"]}
        self.assertEqual(sites, {"LinkedIn": True, "Facebook": False})
        queries = b["general_queries"] + [q for n in self.shipped["_niches"] for q in n["browser_queries"]]
        for q in queries:
            self.assertIn('"', q)
            self.assertEqual(q.count('"') % 2, 0, q)
            self.assertNotIn(" OR ", q)
        for hour in (0, 6, 12, 18):
            for s in lf.browser_plan(self.shipped, at_utc_hour(hour))["searches"]:
                if s["site"] == "Facebook":
                    self.assertNotIn('"', s["query"])
                    self.assertNotIn("%22", s["url"].split("?", 1)[1])
                else:
                    self.assertIn('"', s["query"])
                    self.assertIn("%22", s["url"].split("keywords=", 1)[1].split("&", 1)[0])
        for n in self.shipped["_niches"]:
            self.assertGreaterEqual(len(n["browser_queries"]), b["niche_queries_per_run"], n["key"])

    def test_plain_query_drops_only_the_quotes(self):
        self.assertEqual(lf.plain_query('"looking for"  shopify developer'), "looking for shopify developer")
        self.assertEqual(lf.plain_query('""'), "")

    def test_bad_queries_and_sites_are_rejected(self):
        breakers = [
            lambda c: c["browser"].update(general_queries=['"looking for a freelancer']),
            lambda c: c["browser"].update(general_queries=["need a website OR need an app"]),
            lambda c: c["browser"].update(general_queries=['""']),
            lambda c: c["niches"][0].update(browser_queries=['"need n8n', "need zapier"]),
            lambda c: c["browser"]["social_sites"][0].pop("exact_phrases"),
            lambda c: c["browser"]["social_sites"][1].update(exact_phrases="no"),
            lambda c: c["browser"].update(general_queries=['"" shopify developer']),  # review 6 finding 5
            lambda c: c["browser"].update(general_queries=["shopify AND developer"]),
            lambda c: c["browser"].update(general_queries=["shopify NOT agency"]),
            lambda c: c["browser"].update(general_queries=["(shopify developer)"]),
            lambda c: c["browser"].update(general_queries=["\u201clooking for\u201d shopify developer"]),  # finding 3
        ]
        for n, breaker in enumerate(breakers):
            raw = self.raw()
            breaker(raw)
            with self.subTest(n), self.assertRaises(lf.InputError):
                lf.load_config(self.write("bad.json", raw))

    def test_a_facebook_search_logged_with_the_quoted_text_still_counts(self):
        lf.cmd_collect(self.shipped, self.state, FakeClient(routes(self.shipped)), NOW)
        plan = self.state.candidates()["browser_plan"]
        quoted = next(s["query"] for s in plan["searches"] if s["site"] == "LinkedIn")
        out = lf.cmd_add(self.shipped, self.state, self.write("browser.json", {
            "searched": [{"site": "Facebook", "query": quoted, "posts_seen": 3}]}), NOW)
        self.assertEqual(out["searches_logged"], 1)
        self.assertEqual(self.state.candidates()["searched"][0]["query"], lf.plain_query(quoted))

    def test_bad_browser_settings_are_rejected(self):
        breakers = [
            lambda c: c["browser"].update(pause_seconds=[20, 10]),
            lambda c: c["browser"].update(pause_seconds=[5]),
            lambda c: c["browser"].update(pause_seconds=[-1, 5]),
            lambda c: c["browser"].update(pause_seconds=[True, 5]),
            lambda c: c["browser"].update(searches_per_site=0),
            lambda c: c["browser"].update(runs_per_day=25),
            lambda c: c["browser"].update(niche_queries_per_run=1.5),
            lambda c: c["browser"].update(scroll_until_hours=0),
            lambda c: c["browser"].update(max_social_scroll_screens=0),
            lambda c: c["browser"].update(general_queries=[]),
            lambda c: c["browser"].update(general_queries=["ok", " "]),
            lambda c: c["browser"].update(social_sites={}),
            lambda c: c["browser"]["social_sites"][0].update(url="https://www.linkedin.com/search?q=fixed"),
            lambda c: c["browser"]["social_sites"][0].update(wide_url="http://www.linkedin.com/?q={query}"),
            lambda c: c["browser"]["social_sites"].append(dict(c["browser"]["social_sites"][0])),  # same name
            lambda c: c["browser"]["social_sites"][1].update(name=""),
            lambda c: c["browser"].pop("runs_per_day"),
        ]
        for n, breaker in enumerate(breakers):
            raw = self.raw()
            breaker(raw)
            with self.subTest(n), self.assertRaises(lf.InputError):
                lf.load_config(self.write("bad.json", raw))


class NewNicheTaggingTests(Base):
    def item(self, title, text=""):
        return {"id": "s:1", "source": "s", "url": "https://x.example/1", "title": title, "text": text,
                "posted_at": iso(1), "budget": None}

    def test_security_and_healthcare_posts_are_tagged(self):
        cases = {"Our WordPress site was hacked, need cleanup": "security",
                 "Malware removal and a security audit for our store": "security",
                 "HIPAA compliant patient portal": "healthcare",
                 "Telehealth web app with FHIR integration": "healthcare",
                 "ETL into Postgres from our CRM": "integrations"}
        for title, key in cases.items():
            out = lf.add_signals(self.cfg, self.item(title))
            self.assertIn(key, out["niches"], title)
            self.assertTrue(out["service_match"], title)

    def test_everyday_words_do_not_tag_security(self):
        for title in ("Growth hacking tips for founders", "I hacked together a quick prototype"):
            self.assertNotIn("security", lf.add_signals(self.cfg, self.item(title))["niches"], title)


class BrowserPlanTests(Base):
    def test_every_niche_is_searched_every_day(self):
        b = self.cfg["browser"]
        covered: list[str] = []
        for hour in (18, 0, 6, 12):  # the scheduled runs (00, 06, 12, 18 in UTC+6) in UTC
            covered += lf.browser_plan(self.cfg, at_utc_hour(hour))["niches"]
        self.assertEqual(sorted(covered), sorted(n["name"] for n in self.cfg["_niches"]))
        slots = {lf.run_slot(self.cfg, at_utc_hour(h)) for h in (18, 0, 6, 12)}
        self.assertEqual(slots, set(range(b["runs_per_day"])))

    def test_each_run_has_general_and_niche_searches_on_every_site(self):
        b = self.cfg["browser"]
        for hour in range(24):
            plan = lf.browser_plan(self.cfg, at_utc_hour(hour))
            for site in b["social_sites"]:
                mine = [s for s in plan["searches"] if s["site"] == site["name"]]
                queries = [s["query"] for s in mine]
                self.assertLessEqual(len(mine), b["searches_per_site"])
                self.assertEqual(len(queries), len(set(queries)))

                def shown(q, site=site):
                    return q if site["exact_phrases"] else lf.plain_query(q)
                for q in b["general_queries"]:
                    self.assertIn(shown(q), queries)
                niche_qs = [q for n in self.cfg["_niches"] if n["name"] in plan["niches"]
                            for q in lf.todays_queries(n, b["niche_queries_per_run"], at_utc_hour(hour))]
                self.assertTrue(niche_qs)
                for q in niche_qs:
                    self.assertIn(shown(q), queries)

    def test_urls_are_encoded_https_with_the_date_filters(self):
        plan = lf.browser_plan(self.cfg, at_utc_hour(6))
        for s in plan["searches"]:
            self.assertTrue(lf.valid_https_url(s["url"]) and lf.valid_https_url(s["wide_url"]), s)
            self.assertNotIn("{query}", s["url"])
            enc = urllib.parse.quote(s["query"], safe="")
            self.assertIn(enc, s["url"])
            if s["site"] == "LinkedIn":
                self.assertIn("past-24h", s["url"])
                self.assertIn("past-week", s["wide_url"])
                self.assertIn("date_posted", s["url"])

    def test_query_with_special_characters_cannot_change_the_url(self):
        self.cfg["browser"]["general_queries"] = ["a&b=c #x/y?z"]
        s = lf.browser_plan(self.cfg, at_utc_hour(6))["searches"][0]
        self.assertIn("a%26b%3Dc%20%23x%2Fy%3Fz", s["url"])
        self.assertNotIn("#", s["url"])

    def test_search_cap_keeps_general_queries_first(self):
        self.cfg["browser"]["searches_per_site"] = 2
        plan = lf.browser_plan(self.cfg, at_utc_hour(6))
        self.assertEqual([s["query"] for s in plan["searches"] if s["site"] == "LinkedIn"],
                         self.cfg["browser"]["general_queries"][:2])

    def test_collect_saves_the_plan_and_the_scroll_rules(self):
        out = self.collect()
        data = self.state.candidates()
        self.assertEqual(data["browser_plan"], lf.browser_plan(self.cfg, NOW))
        self.assertEqual(data["searched"], [])
        self.assertEqual(out["browser_searches"], len(data["browser_plan"]["searches"]))
        rules = data["rules"]
        for k in ("max_social_scroll_screens", "scroll_until_hours", "pause_seconds"):
            self.assertEqual(rules[k], self.cfg["browser"][k])


class SearchLogTests(Base):
    def setUp(self):
        super().setUp()
        self.collect()
        self.plan = self.state.candidates()["browser_plan"]
        self.linkedin = [s["query"] for s in self.plan["searches"] if s["site"] == "LinkedIn"]

    def add(self, body):
        return lf.cmd_add(self.cfg, self.state, self.write("browser.json", body), NOW)

    def report(self, notes=()):
        return lf.cmd_select(self.cfg, self.state, self.write("judged.json", []), list(notes))["report"]

    def test_a_plain_list_still_works(self):
        out = self.add([post(1)])
        self.assertEqual(out["added"], 1)
        self.assertEqual(out["searches_logged"], 0)

    def test_searches_are_logged_and_reported_per_site(self):
        searched = [{"site": "LinkedIn", "query": q, "posts_seen": 10} for q in self.linkedin]
        searched += [{"site": "Facebook", "query": self.linkedin[0], "posts_seen": 4}]
        out = self.add({"posts": [post(1)], "searched": searched})
        self.assertEqual(out["added"], 1)
        self.assertEqual(out["searches_logged"], len(self.linkedin) + 1)
        report = self.report()
        n = len(self.linkedin)
        self.assertIn(f"LinkedIn: {n} of {n} planned searches done, {10 * n} posts read", report)
        self.assertIn(f"Facebook: 1 of {n} planned searches done, 4 posts read", report)

    def test_site_without_logged_searches_shows_zero(self):
        self.add({"posts": [], "searched": []})
        report = self.report()
        self.assertIn(f"LinkedIn: 0 of {len(self.linkedin)} planned searches done, 0 posts read", report)

    def test_unplanned_and_invalid_searches_do_not_count(self):
        out = self.add({"posts": [], "searched": [
            {"site": "LinkedIn", "query": "something I made up", "posts_seen": 50},
            {"site": "LinkedIn", "query": self.linkedin[0], "posts_seen": -1},
            {"site": "LinkedIn", "query": self.linkedin[0], "posts_seen": "5"},
            {"site": "LinkedIn", "query": self.linkedin[0], "posts_seen": True},
            {"site": "", "query": self.linkedin[0], "posts_seen": 3},
            {"site": "LinkedIn", "query": self.linkedin[0], "posts_seen": 3, "wide": "yes"},
            "LinkedIn",
        ]})
        self.assertEqual(out["searches_rejected"], 6)
        self.assertIn(f"LinkedIn: 0 of {len(self.linkedin)} planned searches done, 0 posts read", self.report())

    def test_repeat_and_wide_searches_count_once_with_their_posts(self):
        q = self.linkedin[0]
        self.add({"posts": [], "searched": [{"site": "LinkedIn", "query": q, "posts_seen": 5}]})
        self.add({"posts": [], "searched": [{"site": "LinkedIn", "query": q, "posts_seen": 7},
                                            {"site": "LinkedIn", "query": q, "posts_seen": 20, "wide": True}]})
        self.assertIn(f"LinkedIn: 1 of {len(self.linkedin)} planned searches done, 27 posts read", self.report())

    def test_junk_searches_are_not_stored_and_cannot_push_out_planned_ones(self):  # review 1, finding 6
        q = self.linkedin[0]
        self.add({"posts": [], "searched": [{"site": "LinkedIn", "query": q, "posts_seen": 3}]})
        junk = [{"site": "LinkedIn", "query": f"made up {i}", "posts_seen": 1} for i in range(600)]
        out = self.add({"posts": [], "searched": junk})
        self.assertEqual(out["searches_not_in_plan"], 600)
        self.assertEqual(len(self.state.candidates()["searched"]), 1)
        self.assertIn(f"LinkedIn: 1 of {len(self.linkedin)} planned searches done, 3 posts read", self.report())

    def test_site_and_query_match_ignoring_case_and_spaces(self):  # review 1, finding 5
        q = self.linkedin[0]
        self.add({"searched": [{"site": "linkedin", "query": "  " + q.upper().replace(" ", "   ") + " ",
                                "posts_seen": 4}]})
        self.assertIn(f"LinkedIn: 1 of {len(self.linkedin)} planned searches done, 4 posts read", self.report())
        self.assertEqual(self.state.candidates()["searched"][0]["query"], q)  # stored as spelled in the plan

    def test_a_log_without_posts_is_kept(self):  # review 1, finding 8
        out = self.add({"searched": [{"site": "Facebook", "query": self.linkedin[0], "posts_seen": 0}]})
        self.assertEqual((out["added"], out["searches_logged"]), (0, 1))
        self.assertIn(f"Facebook: 1 of {len(self.linkedin)} planned searches done, 0 posts read", self.report())

    def test_a_wide_search_alone_counts_as_done(self):
        q = self.linkedin[1]
        self.add({"posts": [], "searched": [{"site": "LinkedIn", "query": q, "posts_seen": 9, "wide": True}]})
        self.assertIn(f"LinkedIn: 1 of {len(self.linkedin)} planned searches done, 9 posts read", self.report())

    def test_a_damaged_search_log_in_state_does_not_crash_add(self):  # review 1, finding 7
        data = self.state.candidates()
        data["searched"] = 5
        self.state.save_candidates(data)
        out = self.add({"posts": [], "searched": [{"site": "LinkedIn", "query": self.linkedin[0], "posts_seen": 2}]})
        self.assertEqual(out["searches_logged"], 1)

    def test_cli_add_takes_the_object_format(self):
        import contextlib
        import io
        live = {**post(5), "posted_at": lf.iso(lf.now_ts() - 3600)}  # the CLI uses the real clock
        path = self.write("browser.json", {"posts": [live], "searched": [
            {"site": "LinkedIn", "query": self.linkedin[0], "posts_seen": 11}]})
        run_id = self.state.start_run(NOW, 5400)[0]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = lf.main(["--config", str(SHIPPED), "--state-dir", str(self.state.dir), "add", str(path),
                            "--run", run_id])
        self.assertEqual(code, 0)
        result = json.loads(out.getvalue())
        self.assertEqual((result["added"], result["searches_logged"]), (1, 1))

    def test_bad_shapes_are_input_errors(self):
        for body in ({"posts": {}}, {"posts": [], "searched": {}}, {"other": []}, "text"):
            with self.subTest(body), self.assertRaises(lf.InputError):
                self.add(body)

    def test_site_names_in_the_report_are_made_safe(self):
        self.state.save_candidates({**self.state.candidates(), "browser_plan": {
            "searches": [{"site": "<!channel> x", "query": "q"}]}})
        self.assertNotIn("<!channel>", self.report())

    def test_report_without_a_plan_has_no_search_lines(self):
        data = self.state.candidates()
        data.pop("browser_plan")
        self.state.save_candidates(data)
        self.assertNotIn("planned searches", self.report())


class ReviewOneTests(Base):
    """Fixes from the first review of the free-sources change (30 November)."""

    def setUp(self):
        super().setUp()
        self.shipped = lf.load_config(SHIPPED)

    def raw(self):
        return json.loads(SHIPPED.read_text(encoding="utf-8"))

    def test_sites_alternate_so_a_cut_short_run_covers_both(self):  # finding 2
        plan = lf.browser_plan(self.cfg, at_utc_hour(6))
        sites = [s["site"] for s in plan["searches"]]
        self.assertEqual(sites[:4], ["LinkedIn", "Facebook", "LinkedIn", "Facebook"])

    def test_config_that_would_drop_a_niche_search_is_rejected(self):  # finding 4
        raw = self.raw()
        raw["browser"]["general_queries"] += ["one more search", "and another search"]
        with self.assertRaises(lf.InputError) as err:
            lf.load_config(self.write("bad.json", raw))
        self.assertIn("searches_per_site", str(err.exception))

    def test_every_niche_in_the_plan_has_its_searches(self):  # finding 4
        b = self.shipped["browser"]
        for hour in range(24):
            plan = lf.browser_plan(self.shipped, at_utc_hour(hour))
            queries = {s["query"] for s in plan["searches"]}
            for n in self.shipped["_niches"]:
                if n["name"] in plan["niches"]:
                    for q in lf.todays_queries(n, b["niche_queries_per_run"], at_utc_hour(hour)):
                        self.assertIn(q, queries, (hour, n["key"]))

    def test_a_run_a_little_early_or_late_keeps_its_slot(self):  # finding 9
        for hour in (18, 0, 6, 12):
            on_time = at_utc_hour(hour) - 60  # at_utc_hour adds one minute
            slot = lf.run_slot(self.cfg, on_time)
            for shift in (-1, -300, 59, 1800):
                self.assertEqual(lf.run_slot(self.cfg, on_time + shift), slot, (hour, shift))

    def test_the_same_query_twice_is_searched_once(self):  # finding 14, review 6 finding 2
        niche = next(n for n in self.cfg["_niches"] if n["key"] == "shopify")
        shopify = lf.todays_queries(niche, 1, at_utc_hour(12))[0]
        self.cfg["browser"]["general_queries"] = [shopify, '"need a website"']
        plan = lf.browser_plan(self.cfg, at_utc_hour(12))  # the slot with the Shopify niche
        self.assertIn("Shopify", " ".join(plan["niches"]))
        for site in ("LinkedIn", "Facebook"):
            queries = [s["query"] for s in plan["searches"] if s["site"] == site]
            self.assertEqual(len(queries), len(set(queries)), site)
            self.assertEqual(sum(lf.norm(q) == lf.norm(shopify) for q in queries), 1, site)

    def test_queries_that_differ_only_by_quotes_are_one_facebook_search(self):  # review 6 finding 2
        self.cfg["browser"]["general_queries"] = ['"need a website"', "need a website", '"looking for a developer"']
        plan = lf.browser_plan(self.cfg, at_utc_hour(6))
        facebook = [s["query"] for s in plan["searches"] if s["site"] == "Facebook"]
        linkedin = [s["query"] for s in plan["searches"] if s["site"] == "LinkedIn"]
        self.assertEqual(facebook.count("need a website"), 1)
        self.assertIn('"need a website"', linkedin)
        self.assertNotIn("need a website", linkedin)  # the same search as the quoted one, up to its quotes

    def test_report_with_shipped_config_has_no_freelancer_lines(self):  # finding 14
        lf.cmd_collect(self.shipped, self.state, FakeClient(routes(self.shipped)), NOW)
        report = lf.cmd_select(self.shipped, self.state, self.write("judged.json", []), [])["report"]
        for text in ("Deep search today", "Trends for your niches", "Bids so far", "freelancer"):
            self.assertNotIn(text, report)
        self.assertIn("planned searches done", report)

    def test_rules_carry_the_widening_and_wait_settings(self):  # findings 1 and 11
        rules = lf.judging_rules(self.shipped)
        b = self.shipped["browser"]
        for k in ("wide_scroll_until_hours", "page_load_wait_seconds", "scroll_wait_seconds"):
            self.assertEqual(rules[k], b[k])
        self.assertGreater(b["wide_scroll_until_hours"], b["scroll_until_hours"])

    def test_bad_widening_and_wait_settings_are_rejected(self):
        breakers = [
            lambda c: c["browser"].update(wide_scroll_until_hours=12),  # shorter than scroll_until_hours
            lambda c: c["browser"].update(scroll_wait_seconds=[3, 2]),
            lambda c: c["browser"].pop("scroll_wait_seconds"),
            lambda c: c["browser"].update(page_load_wait_seconds=-1),
            lambda c: c["browser"].update(wide_scroll_until_hours=24.5),
        ]
        for n, breaker in enumerate(breakers):
            raw = self.raw()
            breaker(raw)
            with self.subTest(n), self.assertRaises(lf.InputError):
                lf.load_config(self.write("bad.json", raw))

    def test_security_words_do_not_fire_on_everyday_posts(self):  # finding 12
        def niches(title):
            return lf.add_signals(self.shipped, {"id": "s:1", "source": "s", "url": "https://x.example/1",
                                                 "title": title, "text": "", "posted_at": iso(1),
                                                 "budget": None})["niches"]
        for title in ("My Facebook account was hacked again", "Leadership means showing vulnerability",
                      "Embrace vulnerability at work"):
            self.assertNotIn("security", niches(title), title)
        for title in ("WordPress plugin vulnerability needs a fix", "Need a vulnerability scan of our app"):
            self.assertIn("security", niches(title), title)


def group_post(title, link="poster", url="https://www.facebook.com/groups/webdevjobs"):
    return {"source": "facebook", "url": url, "title": title, "text": title, "posted_at": iso(2), "link": link}


class PosterLinkTests(Base):
    """LinkedIn and Facebook search results show no post link without a click, so Nod gives the poster's page."""

    def setUp(self):
        super().setUp()
        self.collect()

    def add(self, posts):
        return lf.cmd_add(self.cfg, self.state, self.write("browser.json", {"posts": posts, "searched": []}), NOW)

    def test_two_posts_from_one_group_stay_two_leads(self):
        out = self.add([group_post("Hiring: Website Developer | Budget: $800"),
                        group_post("Need a Shopify developer for our store")])
        self.assertEqual(out["added"], 2, out["results"])

    def test_a_sent_post_does_not_block_the_same_groups_next_post(self):
        first = self.add([group_post("Hiring: Website Developer | Budget: $800")])
        lf.cmd_mark_sent(self.cfg, self.state, [first["results"][0]["id"]], NOW)
        self.collect()
        again = self.add([group_post("Hiring: Website Developer | Budget: $800"),
                          group_post("Need an n8n expert to automate invoices")])
        self.assertEqual([r["result"] for r in again["results"]], ["already sent before", "added"])

    def test_the_same_post_read_twice_counts_once(self):
        out = self.add([group_post("Hiring: Website Developer"), group_post("  hiring:  website developer ")])
        self.assertEqual(out["added"], 1)
        self.assertEqual(out["results"][1]["result"], "duplicate of a current candidate")

    def test_a_post_link_is_still_keyed_by_the_link(self):
        url = "https://www.linkedin.com/feed/update/urn:li:activity:1"
        out = self.add([group_post("Need a developer", "post", url), group_post("Need a developer now", "post", url)])
        self.assertEqual(out["added"], 1)

    def test_an_unknown_link_kind_is_rejected(self):
        out = self.add([group_post("Need a developer", link="profile")])
        self.assertEqual(out["added"], 0)
        self.assertIn("link must be", out["results"][0]["result"])

    def test_the_report_says_the_link_is_the_posters_page(self):
        out = self.add([group_post("Hiring: Website Developer | Budget: $800"),
                        group_post("Need a developer", "post", "https://www.linkedin.com/feed/update/9")])
        ids = [r["id"] for r in out["results"]]
        judged = self.write("judged.json", [{"id": i, "score": 8, "reason": "fits"} for i in ids])
        report = lf.cmd_select(self.cfg, self.state, judged, [])["report"]
        self.assertIn("Poster's page (the post's own link was not shown): https://www.facebook.com/groups/webdevjobs",
                      report)
        self.assertIn("\n   https://www.linkedin.com/feed/update/9", report)


class PosterIdTests(Base):
    """Review 6 finding 1: a post saved with the poster's page must be recognised again in a later run although
    the model copies it a little differently."""

    def setUp(self):
        super().setUp()
        self.collect()

    def send_then_add_again(self, first, again):
        out = lf.cmd_add(self.cfg, self.state, self.write("b1.json", {"posts": [first], "searched": []}), NOW)
        lf.cmd_mark_sent(self.cfg, self.state, [out["results"][0]["id"]], NOW)
        self.collect()
        out = lf.cmd_add(self.cfg, self.state, self.write("b2.json", {"posts": [again], "searched": []}), NOW)
        return out["results"][0]["result"]

    def test_copy_differences_do_not_make_a_new_lead(self):
        base = group_post("Need a Shopify expert")
        variants = [
            dict(base, text="Need a Shopify expert 🛒"),             # emoji dropped one run
            dict(base, title="Shopify expert wanted"),                         # the model's own title
            dict(base, text="Need a \u201cShopify\u201d expert"),            # smart quotes
            dict(base, text="Need a 'Shopify' expert!!"),                      # other punctuation
            dict(base, text="Need a Shopify expert… See more"),          # cut off at See more
            dict(base, text="NEED  A shopify   EXPERT ..."),                   # case and spaces
        ]
        for n, again in enumerate(variants):
            with self.subTest(n):
                self.setUp()
                self.assertEqual(self.send_then_add_again(base, again), "already sent before")

    def test_different_posts_from_one_poster_stay_apart(self):
        self.assertEqual(self.send_then_add_again(group_post("Need a Shopify expert"),
                                                  group_post("Need a WordPress expert")), "added")

    def test_posts_in_other_scripts_are_told_apart(self):
        first = group_post("ওয়েবসাইট দরকার")
        again = group_post("অ্যাপ দরকার")
        self.assertEqual(self.send_then_add_again(first, again), "added")

    def test_a_post_without_words_falls_back_to_its_title(self):
        first = dict(group_post("Website needed"), text="💻💻")
        again = dict(group_post("Shopify store needed"), text="💻💻")
        self.assertEqual(self.send_then_add_again(first, again), "added")

    def test_see_more_is_only_removed_at_the_end(self):
        self.assertEqual(lf.poster_words("I want to see more sales. Need a site"), "i want to see more sales need a site")
        self.assertEqual(lf.poster_words("We need more developers"), "we need more developers")
        self.assertEqual(lf.poster_words("Need a site... more"), "need a site")


class QuoteAndCapTests(Base):
    """Mutation check survivors after review 6."""

    def test_duplicates_do_not_take_a_slot_under_the_search_cap(self):
        b = self.cfg["browser"]
        b["general_queries"] = ['"need a website"', '"need a website"']
        plan = lf.browser_plan(self.cfg, at_utc_hour(12))
        niche_qs = [q for n in self.cfg["_niches"] if n["name"] in plan["niches"]
                    for q in lf.todays_queries(n, b["niche_queries_per_run"], at_utc_hour(12))]
        b["searches_per_site"] = 1 + len(niche_qs)  # room for every unique search, none for the duplicate
        linkedin = [s["query"] for s in lf.browser_plan(self.cfg, at_utc_hour(12))["searches"] if s["site"] == "LinkedIn"]
        self.assertEqual(linkedin, ['"need a website"', *niche_qs])

    def test_typographic_quotes_never_reach_facebook(self):
        self.assertEqual(lf.plain_query("\u201clooking for\u201d shopify \u00abdev\u00bb \u201ehelp\u201d"),
                         "looking for shopify dev help")

    def test_single_and_typographic_quotes_do_not_matter_when_matching_a_logged_search(self):
        for logged in ("'looking for' shopify developer", "\u2018looking for\u2019 shopify developer",
                       "\u201clooking for\u201d shopify developer"):
            self.assertEqual(lf.norm(logged), lf.norm('"looking for" shopify developer'), logged)

    def test_a_query_needs_words(self):
        for q in ("", "   ", '""', '" "'):
            self.assertFalse(lf.valid_query(q), repr(q))
        self.assertTrue(lf.valid_query('"looking for" shopify developer'))


class RunTimeTests(Base):
    """Run 2 (30 November, 15:04) was stopped by Nod's 30-minute turn limit before it reported."""

    def setUp(self):
        super().setUp()
        self.shipped = lf.load_config(SHIPPED)

    def test_the_plan_carries_a_browser_deadline(self):
        now = at_utc_hour(6)
        plan = lf.browser_plan(self.shipped, now)
        minutes = self.shipped["browser"]["time_budget_minutes"]
        self.assertEqual(plan["deadline"], lf.iso(now + minutes * 60))
        self.assertLessEqual(minutes, lf.MAX_BROWSER_MINUTES)
        self.assertEqual(lf.judging_rules(self.shipped)["browser_time_budget_minutes"], minutes)

    def test_collect_saves_the_deadline(self):
        lf.cmd_collect(self.shipped, self.state, FakeClient(routes(self.shipped)), NOW)
        self.assertEqual(self.state.candidates()["browser_plan"]["deadline"],
                         lf.iso(NOW + self.shipped["browser"]["time_budget_minutes"] * 60))

    def test_shipped_plan_is_small_enough_for_one_run(self):
        b = self.shipped["browser"]
        for hour in (18, 0, 6, 12):
            plan = lf.browser_plan(self.shipped, at_utc_hour(hour))
            per_site = len(plan["searches"]) / len(b["social_sites"])
            self.assertLessEqual(per_site, 6, hour)
            self.assertLessEqual(b["max_social_scroll_screens"], 5)

    def test_niche_queries_take_turns_by_day(self):
        niche = {"browser_queries": ['"a" x', '"b" y']}
        day = 86400
        seen = [lf.todays_queries(niche, 1, NOW + d * day)[0] for d in range(4)]
        self.assertEqual(set(seen), {'"a" x', '"b" y'})
        self.assertNotEqual(seen[0], seen[1])
        self.assertEqual(seen[0], seen[2])
        self.assertEqual(lf.todays_queries(niche, 5, NOW), lf.todays_queries(niche, 2, NOW))
        self.assertEqual(len(lf.todays_queries(niche, 2, NOW)), 2)

    def test_every_niche_query_is_searched_within_two_days(self):
        b = self.shipped["browser"]
        searched = set()
        for d in range(2):
            for hour in (18, 0, 6, 12):
                searched |= {s["query"] for s in lf.browser_plan(self.shipped, at_utc_hour(hour) + d * 86400)["searches"]}
        for n in self.shipped["_niches"]:
            for q in n["browser_queries"][:2]:
                self.assertIn(q, searched, n["key"])
        self.assertEqual(b["niche_queries_per_run"], 1)

    def test_bad_time_budgets_are_rejected(self):
        for value in (0, lf.MAX_BROWSER_MINUTES + 1, "16", None):
            raw = json.loads(SHIPPED.read_text(encoding="utf-8"))
            raw["browser"]["time_budget_minutes"] = value
            with self.subTest(value), self.assertRaises(lf.InputError):
                lf.load_config(self.write("bad.json", raw))
        raw = json.loads(SHIPPED.read_text(encoding="utf-8"))
        raw["browser"].pop("time_budget_minutes")
        with self.assertRaises(lf.InputError):
            lf.load_config(self.write("bad.json", raw))


class JudgedTitleTests(Base):
    """Live run 3 (30 November, 16:42): the model took ids from a list read before `add` re-sorted the candidates,
    so its first select put reasons on the wrong posts, one of them an unpaid offer."""

    def setUp(self):
        super().setUp()
        self.collect()
        out = lf.cmd_add(self.cfg, self.state, self.write("b.json", {"posts": [
            group_post("Need a Shopify developer for our store"),
            group_post("Unpaid internship for AI engineers")], "searched": []}), NOW)
        self.ids = [r["id"] for r in out["results"]]

    def select(self, judged):
        return lf.cmd_select(self.cfg, self.state, self.write("judged.json", judged), [])

    def test_a_judgment_for_another_post_is_refused(self):
        out = self.select([{"id": self.ids[1], "title": "Need a Shopify developer for our store", "score": 8,
                            "reason": "fits"}])
        self.assertEqual(out["title_mismatch_ids"], [self.ids[1]])
        self.assertEqual(out["selected_ids"], [])

    def test_a_matching_title_is_accepted_despite_copy_differences(self):
        out = self.select([{"id": self.ids[0], "title": "need a SHOPIFY developer for our store!! \U0001f6d2",
                            "score": 8, "reason": "fits"}])
        self.assertEqual(out["title_mismatch_ids"], [])
        self.assertEqual(out["selected_ids"], [self.ids[0]])

    def test_a_judgment_without_a_title_still_counts(self):
        out = self.select([{"id": self.ids[0], "score": 8, "reason": "fits"}])
        self.assertEqual(out["selected_ids"], [self.ids[0]])

    def test_a_title_that_is_not_text_is_refused(self):
        out = self.select([{"id": self.ids[0], "title": 7, "score": 8, "reason": "fits"}])
        self.assertEqual(out["title_mismatch_ids"], [self.ids[0]])

    def test_only_the_opening_of_a_long_title_must_match(self):
        long_title = "Need a Shopify developer for our store with custom checkout, apps and a migration from Wix"
        self.assertTrue(lf.same_title(long_title[:45] + " (shortened)", long_title))
        self.assertFalse(lf.same_title("Need a Shopify dev", long_title))
