"""Unit tests for leadfinder.py. Synthetic data only; no network."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import leadfinder as lf

NOW = 1_800_000_000.0  # fixed clock
HOUR = 3600


def with_freelancer(c):
    """The shipped config has Freelancer, the daily deep search and trends switched off (the owner wants only
    sources where applying is free); the code still supports them, so most tests switch them back on."""
    c["sources"]["freelancer"]["enabled"] = True
    c["rotation"]["enabled"] = True
    c["trends"]["enabled"] = True
    return c


def cfg():
    return with_freelancer(lf.load_config(HERE.parent / "config.json"))


def iso(hours_ago: float) -> str:
    return lf.iso(NOW - hours_ago * HOUR)


class FakeClient:
    """Returns canned bodies by URL prefix; raises for prefixes mapped to an exception."""

    def __init__(self, routes: dict[str, object]):
        self.routes = routes
        self.calls: list[tuple[str, dict | None]] = []

    def get(self, url, params=None):
        self.calls.append((url, params))
        for prefix, body in self.routes.items():
            if url.startswith(prefix):
                if isinstance(body, Exception):
                    raise body
                return body if isinstance(body, bytes) else json.dumps(body).encode()
        raise ValueError("HTTP 404")


def freelancer_body(projects):
    return {"status": "success", "result": {"projects": projects}}


def project(pid, title, hours_ago, *, kind="fixed", low=300, high=600, cur="USD", text="Need a developer"):
    return {"id": pid, "title": title, "seo_url": f"php/{pid}-x", "time_submitted": int(NOW - hours_ago * HOUR),
            "type": kind, "currency": {"code": cur}, "budget": {"minimum": low, "maximum": high},
            "preview_description": text}


def topic(tid, title, hours_ago, excerpt="We need help", pinned=False):
    return {"id": tid, "slug": f"t-{tid}", "title": title, "excerpt": excerpt, "created_at": iso(hours_ago),
            "pinned": pinned, "closed": False, "archived": False}


RSS = b"""<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>
<rss><channel><item><title>WordPress plugin developer needed &amp; fast</title>
<link>https://jobs.example.org/job/1/</link><guid>https://jobs.example.org/?p=1</guid>
<pubDate>%s</pubDate><description><![CDATA[<p>Contract: build a WooCommerce plugin, budget $2,000 &b;</p>]]></description></item>
</channel></rss>"""


def routes(c, **override):
    base = {
        c["sources"]["freelancer"]["endpoint"]: freelancer_body([
            project(1, "Build n8n workflow for CRM", 2),
            project(2, "Website redesign", 30, kind="hourly", low=10, high=15),          # below floor
            project(3, "Simple WordPress site", 5, low=1000, high=3000, cur="INR"),      # $36 fixed: below minimum
            project(4, "AI agent for support inbox", 100, kind="hourly", low=30, high=50),
        ]),
        c["sources"]["discourse"]["forums"][0]["url"]: {"topic_list": {"topics": [
            topic(10, "About the Jobs category", 1, pinned=True),
            topic(11, "[HIRING] n8n expert for automation", 3),
            topic(12, "[For Hire] n8n developer available", 1),
            {**topic(13, "Looking to hire an n8n expert", 4), "closed": True},
        ]}},
        c["sources"]["discourse"]["forums"][1]["url"]: {"topic_list": {"topics": []}},
        c["sources"]["hackernews"]["endpoint"]: {"hits": [
            {"objectID": "900", "created_at_i": int(NOW - 200 * HOUR),
             "comment_text": "SEEKING FREELANCER | React web app | Remote<p>We need a full-stack developer."},
            {"objectID": "901", "created_at_i": int(NOW - 2 * HOUR), "comment_text": "SEEKING WORK | me"},
        ]},
        c["sources"]["rss"]["feeds"][0]["url"]: RSS % iso(20).encode(),
        c["sources"]["himalayas"]["endpoint"]: {"jobs": [
            {"title": "Senior engineer", "employmentType": "Full Time", "applicationLink": "https://h.example/1",
             "guid": "g1", "excerpt": "software developer", "pubDate": int(NOW - HOUR)},
            {"title": "Freelance Shopify developer", "employmentType": "Contractor", "applicationLink": "https://h.example/2",
             "guid": "g2", "excerpt": "Shopify store build", "pubDate": int(NOW - 10 * HOUR)},
        ]},
    }
    base.update(override)
    return base


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cfg = cfg()
        self.state = lf.State(self.dir / "state")

    def tearDown(self):
        self.tmp.cleanup()

    def collect(self, **override):
        return lf.cmd_collect(self.cfg, self.state, FakeClient(routes(self.cfg, **override)), NOW)

    def write(self, name, data):
        p = self.dir / name
        p.write_text(json.dumps(data), encoding="utf-8")
        return p


class ConfigTests(Base):
    def test_rejects_retention_shorter_than_window(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        raw["retention_days"] = 10
        p = self.write("bad.json", raw)
        with self.assertRaises(lf.InputError):
            lf.load_config(p)

    def test_rejects_unsorted_windows(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        raw["windows_hours"] = [24, 6]
        with self.assertRaises(lf.InputError):
            lf.load_config(self.write("bad.json", raw))


class CollectTests(Base):
    def test_collects_filters_and_reports_every_source(self):  # A1, A2, A3, A4
        out = self.collect()
        ids = {c["id"] for c in self.state.candidates()["candidates"]}
        rss_id = next(i for i in ids if i.startswith("rss-"))
        him_id = next(i for i in ids if i.startswith("himalayas:"))
        self.assertEqual(ids, {"freelancer:1", "freelancer:4", "forum-n8n-forum-jobs:11", "forum-n8n-forum-jobs:13",
                               "hackernews:900", rss_id, him_id})
        self.assertNotIn("freelancer:2", ids)  # hourly below floor
        self.assertNotIn("freelancer:3", ids)  # INR fixed below minimum
        self.assertEqual(set(out["sources"]), set(lf.ADAPTERS))
        self.assertTrue(all(v["status"] == "ok" for v in out["sources"].values()))

    def test_candidate_fields_are_normalized(self):  # A2
        self.collect()
        c = {x["id"]: x for x in self.state.candidates()["candidates"]}["freelancer:1"]
        self.assertEqual(c["url"], "https://www.freelancer.com/projects/php/1-x")
        self.assertEqual(c["posted_at"], iso(2))
        self.assertEqual(c["age_hours"], 2.0)
        self.assertEqual(c["budget"]["max_usd"], 600.0)
        self.assertEqual(len(c["keys"]), 2 + (lf.fingerprint(c["text"]) is not None))

    def test_sorted_newest_first(self):
        self.collect()
        ages = [c["age_hours"] for c in self.state.candidates()["candidates"]]
        self.assertEqual(ages, sorted(ages))

    def test_failing_source_does_not_stop_others(self):  # A1
        c = self.cfg
        out = self.collect(**{c["sources"]["freelancer"]["endpoint"]: ValueError("HTTP 503")})
        self.assertEqual(out["sources"]["freelancer"]["status"], "error")
        self.assertIn("503", out["sources"]["freelancer"]["error"])
        self.assertEqual(out["sources"]["hackernews"]["status"], "ok")
        self.assertGreater(out["candidates"], 0)

    def test_malformed_json_is_a_source_error(self):  # A1
        c = self.cfg
        out = self.collect(**{c["sources"]["himalayas"]["endpoint"]: b"<html>blocked</html>"})
        self.assertEqual(out["sources"]["himalayas"]["status"], "error")

    def test_disabled_source_not_called(self):
        self.cfg["sources"]["freelancer"]["enabled"] = False
        client = FakeClient(routes(self.cfg))
        out = lf.cmd_collect(self.cfg, self.state, client, NOW)
        self.assertEqual(out["sources"]["freelancer"], {"status": "disabled"})
        self.assertFalse(any("freelancer" in u for u, _ in client.calls))

    def test_rss_parser_does_not_expand_entities(self):  # A8
        items = lf.parse_feed(RSS % b"Thu, 26 Nov 2026 06:34:49 +0000", 200)
        self.assertEqual(len(items), 1)
        self.assertNotIn("aaaaaaaaaa", items[0]["text"])
        self.assertEqual(items[0]["title"], "WordPress plugin developer needed & fast")

    def test_one_busy_source_cannot_crowd_out_others(self):
        self.cfg["max_candidates_per_source"] = 1
        self.collect()
        sources = [c["source"] for c in self.state.candidates()["candidates"]]
        self.assertEqual(sources.count("freelancer"), 1)
        self.assertIn("forum-n8n-forum-jobs", sources)

    def test_max_candidates_cap(self):
        self.cfg["max_candidates"] = 2
        out = self.collect()
        self.assertEqual(out["candidates"], 2)


class FilterTests(Base):
    def item(self, title, text="", hours=1, budget=None, url="https://x.example/p/1"):
        return {"id": "s:1", "source": "s", "url": url, "title": title, "text": text, "posted_at": iso(hours),
                "budget": budget}

    def test_tagged_offers_dropped_unpaid_flagged(self):  # A3
        for title in ["[For Hire] n8n developer", "[Offer] websites built in 3 days", "[OFFERING] Zapier help"]:
            self.assertEqual(lf.drop_reason(self.cfg, self.item(title), NOW), "for-hire or offer tag", title)
        for title in ["Unpaid internship web developer", "Equity only: SaaS MVP developer",
                      "This is unpaid: build our website"]:
            item = self.item(title)
            self.assertIsNone(lf.drop_reason(self.cfg, item, NOW), title)
            self.assertTrue(lf.add_signals(self.cfg, item)["mentions_unpaid_terms"], title)

    def test_other_self_promotion_is_flagged_for_the_judge(self):  # A3
        for title in ["I build websites fast", "Available for work: automation expert",
                      "Open to Opportunities - Full-Stack Developer", "Taking on 2 Bubble projects for November",
                      "8+ years developer LF agency", "Looking for Small n8n Automation Projects"]:
            item = self.item(title)
            self.assertIsNone(lf.drop_reason(self.cfg, item, NOW), title)
            self.assertTrue(lf.add_signals(self.cfg, item)["looks_like_self_promotion"], title)

    def test_hiring_posts_kept(self):
        for title in ["Looking for n8n expert to automate invoices", "Need a WordPress developer",
                      "[HIRING] AI agent for customer support", "We need a Shopify store built",
                      "Looking to Hire an n8n Expert to Build a Lead Management Automation",
                      "Looking for n8n contractors for ongoing project work",
                      "Looking for help with a workflow in n8n", "Need n8n workflow to chase unpaid invoices",
                      "Looking for someone to work on our WordPress website", "Need help with an AI agent build",
                      "Need an API build for our CRM", "Is a React developer available this week?",
                      "Website with no payment gateway yet", "Hire meticulous developer for Shopify",
                      "Volunteer management web app", "Zapier automation for our internship applications"]:
            self.assertIsNone(lf.drop_reason(self.cfg, self.item(title), NOW), title)

    def test_no_service_match_is_a_signal_not_a_drop(self):
        item = self.item("Need a plumber in Brooklyn")
        self.assertIsNone(lf.drop_reason(self.cfg, item, NOW))
        self.assertFalse(lf.add_signals(self.cfg, item)["service_match"])

    def test_unknown_budget_kept(self):  # A4
        self.assertIsNone(lf.drop_reason(self.cfg, self.item("Need a website", budget={"type": "fixed", "max_usd": None}), NOW))

    def test_too_old_and_non_https_dropped(self):
        old = self.item("Need a website", hours=24 * 91)
        self.assertEqual(lf.drop_reason(self.cfg, old, NOW), "older than the largest window")
        plain = self.item("Need a website", url="http://x.example/1")
        self.assertEqual(lf.drop_reason(self.cfg, plain, NOW), "no valid https link")

    def test_canonical_url_removes_tracking(self):
        a = lf.canonical_url("https://WWW.Example.com/post/1/?utm_source=x&b=2&a=1#frag")
        self.assertEqual(a, "https://example.com/post/1?a=1&b=2")
        self.assertEqual(a, lf.canonical_url("http://example.com/post/1?a=1&b=2&fbclid=zz"))


class DedupeAndStateTests(Base):  # A5, A7
    def test_sent_leads_never_return(self):
        self.collect()
        lf.cmd_mark_sent(self.cfg, self.state, ["freelancer:1", "hackernews:900"], NOW)
        self.collect()
        ids = {c["id"] for c in self.state.candidates()["candidates"]}
        self.assertNotIn("freelancer:1", ids)
        self.assertNotIn("hackernews:900", ids)

    def test_cross_post_with_same_text_is_caught(self):
        long_text = "Need a developer to build an AI agent for our support inbox with Gmail and a CRM integration"
        p = self.write("in.json", [
            {"source": "linkedin", "url": "https://linkedin.example/a", "title": "AI agent", "text": long_text,
             "posted_at": iso(1)},
        ])
        added = lf.cmd_add(self.cfg, self.state, p, NOW)
        lf.cmd_mark_sent(self.cfg, self.state, [added["results"][0]["id"]], NOW)
        p2 = self.write("in2.json", [
            {"source": "facebook", "url": "https://facebook.example/b?fbclid=1", "title": "AI agent",
             "text": long_text, "posted_at": iso(1)},
        ])
        out = lf.cmd_add(self.cfg, self.state, p2, NOW)
        self.assertEqual(out["results"][0]["result"], "already sent before")

    def test_seen_file_holds_only_hashes_and_dates(self):
        self.collect()
        lf.cmd_mark_sent(self.cfg, self.state, ["freelancer:1"], NOW)
        raw = (self.dir / "state" / "seen.json").read_text(encoding="utf-8")
        self.assertNotIn("CRM", raw)
        self.assertNotIn("freelancer.com", raw)
        for key, stamp in json.loads(raw)["entries"].items():
            self.assertRegex(key, r"^(freelancer:\d+|url:[0-9a-f]{32}|txt:[0-9a-f]{32})$")
            self.assertEqual(stamp, lf.iso(NOW))

    def test_damaged_state_is_kept_aside_not_reset(self):
        (self.dir / "state").mkdir(exist_ok=True)
        (self.dir / "state" / "seen.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(lf.StateError):
            self.collect()
        kept = list((self.dir / "state").glob("seen.json.damaged-*"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_text(encoding="utf-8"), "{broken")

    def test_cli_exit_code_for_damaged_state(self):
        state_dir = self.dir / "st"
        state_dir.mkdir()
        (state_dir / "seen.json").write_text("[]", encoding="utf-8")
        with mock.patch("sys.stdout"):
            self.assertEqual(lf.main(["--state-dir", str(state_dir), "status"]), 3)

    def test_retention_prunes_old_keys(self):
        self.collect()
        self.state.save_seen({"url:old": lf.iso(NOW - 500 * 86400), "url:new": lf.iso(NOW - 86400)})
        lf.cmd_mark_sent(self.cfg, self.state, ["freelancer:1"], NOW)
        seen = self.state.seen()
        self.assertNotIn("url:old", seen)
        self.assertIn("url:new", seen)

    def test_mark_sent_unknown_id_rejected(self):
        self.collect()
        with self.assertRaises(lf.InputError):
            lf.cmd_mark_sent(self.cfg, self.state, ["freelancer:999"], NOW)

    def test_failed_write_leaves_old_file(self):
        self.state.save_seen({"url:a": lf.iso(NOW)})
        with mock.patch("json.dump", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.state.save_seen({"url:b": lf.iso(NOW)})
        self.assertEqual(self.state.seen(), {"url:a": lf.iso(NOW)})
        self.assertEqual(list((self.dir / "state").glob("*.tmp")), [])


class AddTests(Base):
    def test_browser_posts_validated_filtered_and_deduped(self):
        self.collect()
        p = self.write("in.json", [
            {"source": "LinkedIn", "url": "https://www.linkedin.com/posts/abc?utm_source=share", "title": "Hiring",
             "text": "Looking for an n8n automation freelancer for our CRM", "posted_at": iso(1)},
            {"source": "LinkedIn", "url": "https://linkedin.com/posts/abc", "title": "Hiring",
             "text": "Looking for an n8n automation freelancer for our CRM", "posted_at": iso(1)},
            {"source": "facebook", "url": "https://facebook.com/groups/1/posts/2", "title": "Offer",
             "text": "I build websites, check my portfolio", "posted_at": iso(2)},
            {"source": "reddit", "url": "https://reddit.com/r/x/1", "title": "no time"},
            "not an object",
        ])
        out = lf.cmd_add(self.cfg, self.state, p, NOW)
        results = [r["result"] for r in out["results"]]
        self.assertEqual(results[0], "added")
        self.assertEqual(results[1], "duplicate of a current candidate")
        self.assertEqual(results[2], "added")  # self-promotion reaches the judge, flagged
        self.assertTrue(results[3].startswith("rejected"))
        self.assertTrue(results[4].startswith("rejected"))
        self.assertEqual(out["added"], 2)
        flags = {c["source"]: c["looks_like_self_promotion"] for c in self.state.candidates()["candidates"]
                 if c["source"] in ("linkedin", "facebook")}
        self.assertEqual(flags, {"linkedin": False, "facebook": True})

    def test_bad_input_file(self):
        p = self.dir / "x.json"
        p.write_text("{not json", encoding="utf-8")
        with self.assertRaises(lf.InputError):
            lf.cmd_add(self.cfg, self.state, p, NOW)


class SelectTests(Base):  # A6
    def setUp(self):
        super().setUp()
        self.cfg["min_leads"] = 2  # widening with a minimum of 2; the shipped 1: ShippedMinimumTests

    def judged(self, pairs):
        return self.write("judged.json", [{"id": i, "score": s, "reason": "fits"} for i, s in pairs])

    def candidates_at(self, ages):
        items = []
        for n, age in enumerate(ages):
            item = {"id": f"t:{n}", "source": "t", "url": f"https://t.example/{n}", "title": f"Need website {n}",
                    "text": f"unique text number {n} " * 5, "posted_at": iso(age), "budget": None}
            items.append(lf.annotate(item, NOW))
        self.state.save_candidates({"collected_at": lf.iso(NOW), "candidates": items, "sources": {}})

    def test_uses_six_hours_when_two_exist(self):
        self.candidates_at([1, 3, 30])
        out = lf.cmd_select(self.cfg, self.state, self.judged([("t:0", 7), ("t:1", 6), ("t:2", 9)]))
        self.assertEqual(out["window"], "6h")
        # the 30-hour lead scored 9 fills a free slot (owner review, 5 December 2026): it is no longer hidden
        self.assertEqual(out["selected_ids"], ["t:2", "t:0", "t:1"])
        self.assertFalse(out["shortfall"])

    def test_widens_until_two_found(self):
        self.candidates_at([2, 200, 300])
        out = lf.cmd_select(self.cfg, self.state, self.judged([("t:0", 5), ("t:1", 5), ("t:2", 5)]))
        self.assertEqual(out["window"], "336h")
        self.assertEqual(len(out["selected_ids"]), 3)

    def test_caps_at_max_leads_best_score_first(self):
        self.candidates_at([1, 1, 1, 1, 1, 1, 1])
        out = lf.cmd_select(self.cfg, self.state, self.judged([(f"t:{n}", n) for n in range(7)]))
        self.assertEqual(len(out["selected_ids"]), self.cfg["max_leads"])
        self.assertEqual(out["selected_ids"][0], "t:6")

    def test_shortfall_when_fewer_than_two_qualify(self):
        self.candidates_at([1, 2])
        out = lf.cmd_select(self.cfg, self.state, self.judged([("t:0", 8)]))
        self.assertEqual(out["window"], "all")
        self.assertTrue(out["shortfall"])

    def test_unknown_or_bad_ids_reported_not_selected(self):
        self.candidates_at([1, 2])
        p = self.write("j.json", [{"id": "t:0", "score": 5}, {"id": "nope", "score": 9}, {"id": "t:1"}])
        out = lf.cmd_select(self.cfg, self.state, p)
        self.assertEqual(out["unknown_ids"], ["nope", "t:1"])
        self.assertEqual(out["selected_ids"], ["t:0"])

    def test_report_written_with_leads_window_and_sources(self):
        self.candidates_at([2, 200, 300])
        sources = {"freelancer": {"status": "ok"}, "hackernews": {"status": "error", "error": "HTTP 503"}}
        self.state.save_candidates({**self.state.candidates(), "sources": sources})
        notes = ["Skipped: LinkedIn (needs sign-in)"]
        out = lf.cmd_select(self.cfg, self.state, self.judged([("t:0", 5), ("t:1", 4)]), notes)
        report = (self.dir / "state" / "report.txt").read_text(encoding="utf-8")
        self.assertEqual(report, out["report"])
        self.assertTrue(report.startswith("Lead finder: 2 new leads (widened to 14 days)"))
        self.assertIn("https://t.example/0", report)
        self.assertIn("posted 8 days ago | Budget: not stated", report)
        self.assertIn("Checked: freelancer", report)
        self.assertIn("Failed: hackernews (HTTP 503)", report)
        self.assertIn("Skipped: LinkedIn (needs sign-in)", report)

    def test_report_on_shortfall_and_empty(self):
        self.candidates_at([1, 2])
        out = lf.cmd_select(self.cfg, self.state, self.judged([("t:0", 8)]))
        self.assertIn("Only 1 qualifying lead found", out["report"])
        out = lf.cmd_select(self.cfg, self.state, self.judged([]))
        self.assertTrue(out["report"].startswith("Lead finder: no new qualifying leads this run"))

    def test_budget_and_age_formatting(self):
        self.assertEqual(lf._budget({"type": "hourly", "min": 25, "max": 50, "currency": "USD"}), "USD 25-50 per hour")
        self.assertEqual(lf._budget({"type": "fixed", "min": 300, "max": 300, "currency": "EUR"}), "EUR 300 fixed")
        self.assertEqual(lf._budget(None), "not stated")
        self.assertEqual(lf._age(0.4), "under 1 hour ago")
        self.assertEqual(lf._age(30), "30 hours ago")
        self.assertEqual(lf._age(1.2), "1 hour ago")
        self.assertEqual(lf._age(72), "3 days ago")

    def test_already_sent_never_selected(self):
        self.candidates_at([1, 2])
        lf.cmd_mark_sent(self.cfg, self.state, ["t:0"], NOW)
        out = lf.cmd_select(self.cfg, self.state, self.judged([("t:0", 9), ("t:1", 5)]))
        self.assertEqual(out["selected_ids"], ["t:1"])


class HttpClientTests(unittest.TestCase):  # A8
    def test_refuses_http(self):
        client = lf.HttpClient(cfg())
        with self.assertRaises(ValueError):
            client.get("http://example.com/")

    def test_redirect_limit_and_size_cap(self):
        c = cfg()
        c["http"]["max_redirects"] = 1
        c["http"]["max_response_bytes"] = 10

        class Resp:
            def __init__(self, status, body=b"", location=None):
                self.status, self.body, self.location = status, body, location

            def getheader(self, name):
                return self.location if name == "Location" else None

            def read(self, n):
                out, self.body = self.body[:n], self.body[n:]
                return out

            read1 = read

        responses = []

        class Conn:
            sock = None

            def __init__(self, *a, **k):
                pass

            def connect(self):
                pass

            def request(self, *a, **k):
                pass

            def getresponse(self):
                return responses.pop(0)

            def close(self):
                pass

        client = lf.HttpClient(c, sleep=lambda s: None)
        with mock.patch.object(lf.http.client, "HTTPSConnection", Conn):
            responses[:] = [Resp(301, location="https://a.example/2"), Resp(301, location="https://a.example/3")]
            with self.assertRaisesRegex(ValueError, "redirects"):
                client.get("https://a.example/1")
            responses[:] = [Resp(200, b"x" * 50)]
            with self.assertRaisesRegex(ValueError, "larger"):
                client.get("https://a.example/1")
            responses[:] = [Resp(403, b"no")]
            with self.assertRaisesRegex(ValueError, "HTTP 403"):
                client.get("https://a.example/1")
            responses[:] = [Resp(301, location="http://a.example/plain")]
            with self.assertRaisesRegex(ValueError, "non-HTTPS"):
                client.get("https://a.example/1")


if __name__ == "__main__":
    unittest.main()
