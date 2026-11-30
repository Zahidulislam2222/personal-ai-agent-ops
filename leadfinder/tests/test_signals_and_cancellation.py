"""Tests for judge signals, per-part isolation, judged runs, worker cancellation and input limits.
Synthetic data only; no network.
"""

from __future__ import annotations

import json
import math
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_leadfinder import NOW, Base, FakeClient, cfg, freelancer_body, iso, project, routes

import leadfinder as lf

REVIEW_CLIENT_POSTS = [  # written by the fifth reviewer: genuine clients the old filters dropped
    "Need a CRM for our commission-only sales team",
    "Rails engineer for a 3-month contract",
    "Looking for someone to set up HubSpot integrations",
    "Python dev to build an internal tool",
    "Booking site for our boats for hire",
]


def item(title, text=""):
    return {"id": "s:1", "source": "s", "url": "https://x.example/1", "title": title, "text": text,
            "posted_at": iso(1), "budget": None}


class SignalTests(Base):  # F1 (A3): only bracket tags drop; the rest are signals
    def test_review_client_posts_reach_the_judge_with_a_service_match(self):
        for title in REVIEW_CLIENT_POSTS:
            post = item(title)
            self.assertIsNone(lf.drop_reason(self.cfg, post, NOW), title)
            self.assertTrue(lf.add_signals(self.cfg, post)["service_match"], title)

    def test_collect_adds_every_signal_to_every_candidate(self):
        out = self.collect()
        self.assertGreater(out["candidates"], 0)
        for cand in self.state.candidates()["candidates"]:
            for signal in lf.SIGNALS:
                self.assertIsInstance(cand.get(signal), bool, (cand["id"], signal))

    def test_add_marks_browser_posts_too(self):
        self.collect()
        path = self.write("posts.json", [{"source": "reddit", "url": "https://r.example/p/1", "title": "Need a plumber",
                                          "text": "This is unpaid", "posted_at": iso(2)}])
        lf.cmd_add(self.cfg, self.state, path, NOW)
        added = next(c for c in self.state.candidates()["candidates"] if c["source"] == "reddit")
        self.assertFalse(added["service_match"])
        self.assertTrue(added["mentions_unpaid_terms"])

    def test_clean_posts_fill_the_slots_first(self):
        def cand(n, age, **signals):
            return {"id": f"s:{n}", "source": "s", "age_hours": age, "service_match": True,
                    "looks_like_self_promotion": False, "mentions_unpaid_terms": False, "avoid_topic": False, **signals}

        items = [cand(1, 1, service_match=False), cand(2, 2, mentions_unpaid_terms=True), cand(3, 50), cand(4, 3)]
        self.assertEqual([i["id"] for i in lf.fair_share(items, 2, 10)], ["s:4", "s:3"])
        self.assertEqual([i["id"] for i in lf.fair_share(items, 10, 10)], ["s:4", "s:3", "s:2", "s:1"])

    def test_tag_counts_only_at_the_start_of_the_title(self):  # sixth review F1, F2
        client = item("[Hiring] Need n8n workflow built, $500", "Please no [For Hire] spam replies")
        self.assertIsNone(lf.drop_reason(self.cfg, client, NOW))
        self.assertIsNone(lf.drop_reason(self.cfg, item("Need a site - no [For Hire] replies"), NOW))
        for title in ["[For Hire]React developer available", "  [offer] n8n flows", "[For-Hire] web dev"]:
            self.assertEqual(lf.drop_reason(self.cfg, item(title), NOW), "for-hire or offer tag", title)

    def test_playbook_explains_every_signal(self):
        playbook = (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8")
        for signal in lf.SIGNALS:
            self.assertIn(signal, playbook)


class PartIsolationTests(Base):  # F2 (A4): one broken forum, feed or query does not lose the rest
    def test_one_broken_forum_keeps_the_other_forums(self):
        broken = self.cfg["sources"]["discourse"]["forums"][1]
        out = self.collect(**{broken["url"]: ValueError("HTTP 502")})
        report = out["sources"]["discourse"]
        self.assertEqual(report["status"], "ok")
        self.assertGreater(report["fetched"], 0)
        self.assertEqual(len(report["failed_parts"]), 1)
        self.assertIn(broken["name"], report["failed_parts"][0])
        text = lf.format_report([], "6 hours", 0, out["sources"], [], 2, 6)
        self.assertIn(broken["name"], text.split("Failed:", 1)[1])

    def test_every_forum_broken_fails_the_source(self):
        broken = {f["url"]: ValueError("HTTP 502") for f in self.cfg["sources"]["discourse"]["forums"]}
        out = self.collect(**broken)
        self.assertEqual(out["sources"]["discourse"]["status"], "error")

    def test_one_failing_query_keeps_the_others(self):
        class QueryClient:
            def get(self, url, params=None):
                if params and params.get("query") == "zapier":
                    raise TimeoutError("slow")
                return json.dumps(freelancer_body([project(1, "Build n8n workflow for CRM", 2)])).encode()

        out = lf.src_freelancer(QueryClient(), self.cfg, NOW - 86400)
        projects = [i for i in out if "_part_error" not in i]
        errors = [i["_part_error"] for i in out if "_part_error" in i]
        self.assertEqual(len(projects), 1)  # the same project from every working query counts once
        self.assertEqual(len(errors), 1)
        self.assertIn("zapier", errors[0])

    def test_server_text_in_failed_line_is_neutralised(self):  # sixth review F3
        sources = {"himalayas": {"status": "error", "error": "ValueError: refusing non-HTTPS URL 'http://a/<!channel>'"},
                   "discourse": {"status": "ok", "failed_parts": ["n8n: ValueError: <@here> x"]}}
        failed = lf.format_report([], "6 hours", 0, sources, [], 2, 6).split("Failed:", 1)[1]
        for raw in ("<!channel>", "<@here>", "<", ">"):
            self.assertNotIn(raw, failed)

    def test_deeply_nested_json_is_a_source_error_not_a_crash(self):
        self.assertIn(RecursionError, lf.SOURCE_ERRORS)
        endpoint = self.cfg["sources"]["hackernews"]["endpoint"]
        out = self.collect(**{endpoint: b"[" * 200_000 + b"]" * 200_000})
        self.assertEqual(out["sources"]["hackernews"]["status"], "error")


class JudgedRunTests(Base):  # F3 (A6)
    def test_damaged_missing_or_other_run_counts_as_empty(self):
        self.assertEqual(self.state.judgments("r1"), ([], []))
        (self.state.dir / "judged-run.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.state.judgments("r1"), ([], []))
        (self.state.dir / "judged-run.json").write_text(json.dumps([1, 2]), encoding="utf-8")
        self.assertEqual(self.state.judgments("r1"), ([], []))
        self.state.save_judgments("r1", [{"id": "a", "score": 7}], ["note"])
        self.assertEqual(self.state.judgments("r2"), ([], []))
        self.assertEqual(self.state.judgments("r1"), ([{"id": "a", "score": 7}], ["note"]))

    def test_saved_judgments_keep_one_best_entry_per_id(self):
        self.state.save_judgments("r1", [{"id": "a", "score": 5}, {"id": "a", "score": 8}, {"id": "a", "score": 6},
                                         {"id": "b", "score": True}, "junk", {"score": 9}], [])
        judged, _ = self.state.judgments("r1")
        self.assertEqual(sorted((j["id"], j["score"]) for j in judged), [("a", 8), ("b", True)])

    def test_invalid_scores_never_replace_a_valid_one(self):  # sixth review F4
        self.state.save_judgments("r1", [{"id": "a", "score": 8}, {"id": "a", "score": 99},
                                         {"id": "a", "score": float("inf")}], [])
        self.assertEqual(self.state.judgments("r1")[0], [{"id": "a", "score": 8}])

    def test_deeply_nested_files_count_as_damaged(self):  # sixth review F5
        nested = "[" * 200_000 + "]" * 200_000
        (self.state.dir / "judged-run.json").write_text(nested, encoding="utf-8")
        self.assertEqual(self.state.judgments("r1"), ([], []))
        path = self.dir / "nested.json"
        path.write_text(nested, encoding="utf-8")
        with self.assertRaises(lf.InputError):
            lf.read_judged(path)
        with self.assertRaises(lf.InputError):
            lf.cmd_add(self.cfg, self.state, path, NOW)
        with self.assertRaises(lf.InputError):
            lf.load_config(path)

    def test_notes_from_the_first_select_stay_in_the_report(self):
        items = [lf.annotate({"id": f"t:{n}", "source": "t", "url": f"https://t.example/{n}", "title": f"Need site {n}",
                              "text": f"post {n} " * 15, "posted_at": iso(100 + n), "budget": None}, NOW)
                 for n in range(1, 3)]
        self.state.save_candidates({"collected_at": lf.iso(NOW), "candidates": items, "sources": {}})
        run_id, _ = self.state.start_run(time.time(), 5400)
        args = ["--config", str(HERE.parent / "config.json"), "--state-dir", str(self.state.dir)]
        first = self.write("j1.json", [{"id": "t:1", "score": 8}])
        second = self.write("j2.json", [{"id": "t:2", "score": 9}])
        with mock.patch.object(lf, "HttpClient", lambda c: FakeClient({})):
            self.assertEqual(lf.main([*args, "select", str(first), "--run", run_id, "--note", "Reddit: not signed in"]), 0)
            self.assertEqual(lf.main([*args, "select", str(second), "--run", run_id, "--note", "X: blocked"]), 0)
        report = (self.state.dir / "report.txt").read_text(encoding="utf-8")
        self.assertIn("Reddit: not signed in", report)
        self.assertIn("X: blocked", report)


class WorkerCancellationTests(unittest.TestCase):  # F4 (A8): direct checks of the cancellation points
    def setUp(self):
        self.client = lf.HttpClient(cfg(), sleep=lambda s: None)
        self.cancelled = threading.Event()
        self.cancelled.set()

    def test_read_body_stops_when_cancelled(self):
        resp = mock.Mock()
        with self.assertRaises(TimeoutError):
            self.client._read_body(resp, time.monotonic() + 30, self.cancelled)
        resp.read1.assert_not_called()

    def test_fetch_stops_after_connect_when_cancelled(self):
        conn = mock.Mock()
        conn.sock = mock.Mock()
        sockets: list = []
        with mock.patch.object(lf.http.client, "HTTPSConnection", return_value=conn), self.assertRaises(TimeoutError):
            self.client._fetch("https://x.example/a", time.monotonic() + 30, sockets, self.cancelled)
        conn.request.assert_not_called()
        conn.close.assert_called()
        self.assertEqual(sockets, [conn.sock])

    def test_abandoned_socket_is_shut_down_and_closed(self):
        """close() alone may leave the connection open while http.client holds the socket, and does not wake a
        read blocked on Linux; shutdown() does both. Checked as a call, not by timing: the worker's socket timeout
        is taken from the same time limit, so even without shutdown a blocked read ends at about the limit, and a
        timing test could not tell the two apart. shutdown releases the connection at once instead."""
        release = threading.Event()
        self.addCleanup(release.set)
        sock = mock.Mock()

        class Stalled:
            def __init__(self, host, port=None, timeout=None):
                self.sock = None

            def connect(self):
                self.sock = sock

            def request(self, *args, **kwargs):
                release.wait(10)  # a server that never answers
                raise OSError("released")

            def close(self):
                pass

        c = cfg()
        c["http"]["request_deadline_seconds"] = 0.3
        client = lf.HttpClient(c, sleep=lambda s: None)
        with mock.patch.object(lf.http.client, "HTTPSConnection", Stalled), self.assertRaises(TimeoutError):
            client.get("https://x.example/stalled")
        sock.shutdown.assert_called_once_with(lf.socket.SHUT_RDWR)
        sock.close.assert_called()

    def test_each_client_has_its_own_worker_name(self):
        other = lf.HttpClient(cfg(), sleep=lambda s: None)
        names = []

        def fake_fetch(client):
            def run(url, stop, sockets, cancelled):
                names.append(threading.current_thread().name)
                return b"ok"
            return run

        for c in (self.client, other):
            with mock.patch.object(c, "_fetch", fake_fetch(c)):
                c.get("https://x.example/")
        self.assertEqual(len(set(names)), 2)


class InputLimitTests(Base):  # F5 (A8)
    def test_huge_field_is_cut_before_decoding(self):
        started = time.monotonic()
        out = lf.clean_text("<b>x</b>" * 3_750_000, 700)  # about 30 million characters
        self.assertLess(time.monotonic() - started, 1)
        self.assertLessEqual(len(out), 700)

    def test_nan_and_infinite_exchange_rates_are_config_errors(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        for bad in (math.nan, math.inf, 0):
            raw["budget"]["fx_to_usd"]["EUR"] = bad
            with self.assertRaises(lf.InputError, msg=repr(bad)):
                lf.load_config(self.write("bad.json", raw))

    def test_routes_helper_still_covers_every_source(self):  # guards the fixtures the tests above rely on
        self.assertTrue(all(any(u.startswith(p) for p in routes(self.cfg)) for u in
                            [f["url"] for f in self.cfg["sources"]["discourse"]["forums"]]))


if __name__ == "__main__":
    unittest.main()
