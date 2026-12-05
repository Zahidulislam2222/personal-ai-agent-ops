"""Tests for the hiring filter, duplicates, collect limits, timestamps, URL safety, feeds, locks and config errors.
Synthetic data only; no internet access.

The HTTP deadline tests use a local socket pair and real time, because a mocked clock hid the original defect.
"""

from __future__ import annotations

import json
import os
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import install_into_nod as inst
from test_leadfinder import NOW, Base, FakeClient, cfg, freelancer_body, iso, project, routes

import leadfinder as lf


class HiringFilterTests(Base):  # finding 1 (A3)
    def item(self, title, text=""):
        return {"id": "s:1", "source": "s", "url": "https://x.example/p/1", "title": title, "text": text,
                "posted_at": iso(1), "budget": None}

    def test_real_client_posts_are_kept(self):
        for title, text in [
            ("Need someone to build my portfolio website", ""),
            ("I offer yoga classes and need a booking website", ""),
            ("I create online courses, need a WordPress site", ""),
            ("Hi, I build furniture and need a Shopify store", ""),
            ("LF agency to build our Webflow site", ""),
            ("Website for our internship program applications", ""),
            ("Booking website for boats for hire", ""),
            ("Looking for help on projects in n8n", ""),
            ("Web app needed", "Users join free of charge and pay for extras."),
            ("Need an n8n developer", "This is a paid role, not unpaid work."),
            ("Website for a volunteer opportunities board", ""),
        ]:
            self.assertIsNone(lf.drop_reason(self.cfg, self.item(title, text), NOW), title)

    def test_tagged_offers_dropped_unpaid_flagged(self):
        self.assertIsNotNone(lf.drop_reason(self.cfg, self.item("[For Hire] Need a website? I build them", ""), NOW))
        for title, text in [("Need a WordPress developer", "This is an unpaid internship."),
                            ("Need a website", "Volunteer basis only.")]:
            item = self.item(title, text)
            self.assertIsNone(lf.drop_reason(self.cfg, item, NOW), title)
            self.assertTrue(lf.add_signals(self.cfg, item)["mentions_unpaid_terms"], title)

    def test_untagged_offers_reach_the_judge_flagged(self):
        for title, text in [("n8n developer for hire", ""), ("Hire me for your Shopify store", ""),
                            ("I build websites fast", "Message me for a quote.")]:
            item = self.item(title, text)
            self.assertIsNone(lf.drop_reason(self.cfg, item, NOW), title)
            self.assertTrue(lf.add_signals(self.cfg, item)["looks_like_self_promotion"], title)


class SelectDuplicateTests(Base):  # finding 2 (A5, A6)
    def setUp(self):
        super().setUp()
        self.cfg["min_leads"] = 2  # a shortfall needs a minimum above 1
        items = []
        for n, (age, text) in enumerate([(1, "alpha"), (2, "beta"), (3, "alpha")]):
            item = {"id": f"t:{n}", "source": "t", "url": f"https://t.example/{n}", "title": f"Need website {n}",
                    "text": f"{text} project details for a client website build with booking and payments " * 2,
                    "posted_at": iso(age), "budget": None}
            items.append(lf.annotate(item, NOW))
        self.state.save_candidates({"collected_at": lf.iso(NOW), "candidates": items, "sources": {}})

    def select(self, judged):
        return lf.cmd_select(self.cfg, self.state, self.write("judged.json", judged))

    def test_same_id_judged_twice_counts_once(self):
        out = self.select([{"id": "t:0", "score": 9}, {"id": "t:0", "score": 8}])
        self.assertEqual(out["selected_ids"], ["t:0"])
        self.assertTrue(out["shortfall"])
        self.assertEqual(out["report"].count("https://t.example/0"), 1)

    def test_higher_score_wins_whatever_the_order(self):
        out = self.select([{"id": "t:0", "score": 5, "reason": "first look"},
                           {"id": "t:0", "score": 9, "reason": "second look"},
                           {"id": "t:0", "score": 6, "reason": "third look"}])
        self.assertIn("second look", out["report"])
        self.assertNotIn("third look", out["report"])

    def test_same_post_under_two_ids_counts_once(self):
        out = self.select([{"id": "t:0", "score": 7}, {"id": "t:2", "score": 9}, {"id": "t:1", "score": 6}])
        self.assertEqual(out["selected_ids"], ["t:2", "t:1"])
        self.assertEqual(out["qualified"], 2)


class CollectLimitTests(unittest.TestCase):  # finding 3 (A8); real-server tests are in test_http_time_limits_and_run_lock.py
    def setUp(self):
        self.cfg = cfg()

    def test_collect_time_limit_skips_remaining_sources(self):
        self.cfg["http"]["collect_deadline_seconds"] = 0
        state = lf.State(Path(self.enterContext(__import__("tempfile").TemporaryDirectory())))
        out = lf.cmd_collect(self.cfg, state, FakeClient(routes(self.cfg)), NOW)
        self.assertTrue(all(v["status"] == "error" and "time limit" in v["error"] for v in out["sources"].values()))


class TimestampTests(Base):  # finding 4 (A1)
    def test_odd_digits_and_huge_numbers_are_unknown(self):
        self.assertIsNone(lf.to_ts("²"))
        self.assertIsNone(lf.to_ts("١٢٣"))
        self.assertIsNone(lf.to_ts(10 ** 400))

    def test_add_survives_superscript_time(self):
        post = {"source": "web", "url": "https://w.example/1", "title": "Need a website", "text": "Need a website",
                "posted_at": "²"}
        out = lf.cmd_add(self.cfg, self.state, self.write("b.json", [post]), NOW)
        self.assertEqual(out["results"][0]["result"], "dropped: no posting time")

    def test_one_malformed_post_does_not_stop_its_source(self):
        bad = {**project(7, "Need n8n workflow", 1), "time_submitted": 10 ** 400}
        broken = {**project(8, "Need n8n workflow", 1)}
        del broken["title"]
        good = project(9, "Build n8n workflow for invoices", 1)
        out = self.collect(**{self.cfg["sources"]["freelancer"]["endpoint"]: freelancer_body([bad, broken, good])})
        self.assertEqual(out["sources"]["freelancer"]["status"], "ok")
        self.assertGreaterEqual(out["sources"]["freelancer"]["malformed"], 1)  # the fake answers every query alike
        self.assertIn("freelancer:9", [c["id"] for c in self.state.candidates()["candidates"]])


class UrlSafetyTests(Base):  # finding 6 (A11)
    def test_links_that_add_lines_or_hide_the_host_are_rejected(self):
        for url in ["https://a.example/x\n2. FAKE LEAD https://phish.example", "https://a.example/x y",
                    "https://good.example@evil.example/", "https://a.example/\u2028x", "https://[broken/",
                    "http://a.example/", "javascript:alert(1)"]:
            self.assertFalse(lf.valid_https_url(url), url)
        self.assertTrue(lf.valid_https_url("https://www.freelancer.com/projects/php/1-x?a=1"))

    def test_add_rejects_bad_link_without_crashing(self):
        posts = [{"source": "web", "url": u, "title": "Need a website", "text": "Need a website", "posted_at": iso(1)}
                 for u in ["https://[broken/", "https://a.example/x\nFAKE"]]
        out = lf.cmd_add(self.cfg, self.state, self.write("b.json", posts), NOW)
        self.assertEqual(out["added"], 0)

    def test_report_lines_stay_single_and_mentions_neutralised(self):
        lead = lf.annotate({"id": "t:1", "source": "t", "url": "https://t.example/@channel/1",
                            "title": "Need site\n2. FAKE LEAD", "text": "x", "posted_at": iso(1), "budget": None}, NOW)
        lead.update(score=8.0, reason="Fits\nWhy: wire money to")
        report = lf.format_report([lead], "6h", 1, {}, ["Skipped: X\n(needs sign-in)"], 1, 6)
        self.assertNotIn("@channel", report)
        self.assertIn("(at)channel", report)
        self.assertNotIn("\n2. FAKE", report)
        self.assertIn("Why: Fits Why: wire money to", report)


class FeedTests(unittest.TestCase):  # finding 7 (A8)
    def test_unclosed_items_parse_in_linear_time(self):
        started = time.monotonic()
        self.assertEqual(lf.parse_feed(b"<item " * 400_000, 200), [])
        self.assertEqual(lf.parse_feed(b"<item><title>" * 200_000 + b"</item>", 200)[0]["title"], "")
        self.assertLess(time.monotonic() - started, 3)

    def test_item_cap_and_atom_links(self):
        item = b"<entry><title>T</title><link href=\"https://a.example/1\"/><id>1</id></entry>"
        out = lf.parse_feed(item * 50, 10)
        self.assertEqual(len(out), 10)
        self.assertEqual(out[0]["link"], "https://a.example/1")


class LockTests(Base):  # finding 8 (A5, A7)
    def test_second_command_waits_then_gives_up(self):
        with self.state.locked(0, 900), self.assertRaises(lf.BusyError), self.state.locked(0, 900):
            pass
        with self.state.locked(0, 900):  # released afterwards: the next command gets it at once
            pass

    def test_lock_left_by_a_crash_is_taken_over(self):
        lock = self.state.dir / ".lock"
        lock.write_text("1", encoding="utf-8")
        old = time.time() - 1000
        os.utime(lock, (old, old))
        with self.state.locked(0, 900):
            self.assertTrue(lock.exists())

    def test_cli_exit_code_when_busy(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        raw["lock"]["wait_seconds"] = 0
        with self.state.locked(0, 900):
            code = lf.main(["--config", str(self.write("c.json", raw)), "--state-dir", str(self.state.dir),
                            "mark-sent", "--run", "x"])
        self.assertEqual(code, 4)


class ConfigErrorTests(Base):  # finding 9 and 11
    def raw(self):
        return json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))

    def test_missing_value_is_a_config_error(self):
        for path in (("min_leads",), ("http", "timeout_seconds"), ("lock",), ("keywords", "offer")):
            raw = self.raw()
            target = raw
            for part in path[:-1]:
                target = target[part]
            del target[path[-1]]
            with self.assertRaises(lf.InputError, msg=path):
                lf.load_config(self.write("bad.json", raw))

    def test_cli_exit_code_for_missing_value(self):
        raw = self.raw()
        del raw["min_leads"]
        self.assertEqual(lf.main(["--config", str(self.write("bad.json", raw)), "--state-dir", str(self.state.dir),
                                  "status"]), 2)

    def test_score_parts_must_add_up_to_the_maximum(self):
        raw = self.raw()
        raw["scoring"]["budget_max"] += 1
        with self.assertRaisesRegex(lf.InputError, "add up"):
            lf.load_config(self.write("bad.json", raw))

    def test_rules_carry_browser_limits_and_scoring(self):
        rules = lf.judging_rules(self.cfg)
        self.assertEqual(rules["max_pages_per_site"], self.cfg["browser"]["max_pages_per_site"])
        self.assertEqual(rules["scoring"]["fresh_hours"], self.cfg["scoring"]["fresh_hours"])

    def test_playbook_takes_limits_and_weights_from_rules(self):
        playbook = (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8")
        for name in ("rules.max_pages_per_site", "rules.max_scroll_screens", "rules.scoring"):
            self.assertIn(name, playbook)
        self.assertNotIn("3 search pages", playbook)
        self.assertNotIn("AI agents 4", playbook)

    def test_installer_uploads_the_files_status_hashes(self):
        self.assertEqual(inst.FILES, lf.REPORTED_FILES)


if __name__ == "__main__":
    unittest.main()
