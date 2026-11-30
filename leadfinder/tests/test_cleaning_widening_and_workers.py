"""Tests for keyword design, text cleaning, window widening, run recovery, workers and rate validation.
Synthetic data only; HTTP tests use a local server on 127.0.0.1.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_http_time_limits_and_run_lock import LIMIT, SLACK, LocalServer
from test_leadfinder import NOW, Base, FakeClient, cfg, iso

import leadfinder as lf

CLIENT_POSTS = [  # genuine client phrasings: all must reach the judge
    "I create online courses and want to hire someone to build my WordPress site",
    "I offer yoga classes and require a booking website. Budget: $600",
    "I build custom furniture. Who can make me a Shopify store? Paying $1,500",
    "Our agency is taking on more projects and we want to automate onboarding in n8n. Paid, $45/h",
    "Need an n8n developer. This is not equity-only.",
    "Web app developer needed, not commission-only",
    "We are not asking anyone to work for free: $800 for a WordPress site",
    "App for students writing an essay, need a React developer",
    "This is a volunteer management web app we need built",
    "LF agency for our Webflow redesign",
    "Need two websites built for our clinics",
]
TAGGED_ADS = ["[Offer] AI chatbot for your business", "[For Hire] WordPress developer"]
UNTAGGED_ADS = ["For Hire: n8n automation expert", "Need a website? I build them fast", "Looking for an n8n expert? Hire me",
                "Freelance full-stack developer available for work"]


def item(title, text=""):
    return {"id": "s:1", "source": "s", "url": "https://x.example/1", "title": title, "text": text,
            "posted_at": iso(1), "budget": None}


class KeywordDesignTests(Base):  # F1 (A3)
    def test_genuine_client_posts_are_never_dropped(self):
        for title in CLIENT_POSTS:
            self.assertIsNone(lf.drop_reason(self.cfg, item(title), NOW), title)

    def test_only_tagged_adverts_are_dropped(self):
        for title in TAGGED_ADS:
            self.assertIsNotNone(lf.drop_reason(self.cfg, item(title), NOW), title)
        for title in UNTAGGED_ADS:
            self.assertIsNone(lf.drop_reason(self.cfg, item(title), NOW), title)
            self.assertTrue(lf.add_signals(self.cfg, item(title))["looks_like_self_promotion"], title)

    def test_playbook_tells_the_judge_about_the_flag(self):
        self.assertIn("looks_like_self_promotion", (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8"))


class CleanTextTests(unittest.TestCase):  # F2 (A8)
    def test_huge_encoded_field_is_fast_and_bounded(self):
        started = time.monotonic()
        out = lf.clean_text("&amp;lt;" * 1_250_000, 700)
        self.assertLess(time.monotonic() - started, 1)
        self.assertLessEqual(len(out), 700)

    def test_unclosed_tags_do_not_swallow_text(self):
        self.assertEqual(lf.clean_text("a <b c <i>d</i>", 100), "a <b c d")


class WideningMergeTests(Base):  # F3 (A6)
    def main(self, *args):
        with mock.patch.object(lf, "HttpClient", lambda c: FakeClient({})):
            return lf.main(["--config", str(HERE.parent / "config.json"), "--state-dir", str(self.state.dir), *args])

    def test_second_select_keeps_the_first_pass(self):
        items = [lf.annotate({"id": f"t:{n}", "source": "t", "url": f"https://t.example/{n}", "title": f"Need site {n}",
                              "text": f"post {n} " * 15, "posted_at": iso(100 + n), "budget": None}, NOW)
                 for n in range(1, 4)]
        self.state.save_candidates({"collected_at": lf.iso(NOW), "candidates": items, "sources": {}})
        run_id, _ = self.state.start_run(time.time(), 5400)
        first = self.write("j1.json", [{"id": "t:1", "score": 8}, {"id": "t:2", "score": 7}])
        second = self.write("j2.json", [{"id": "t:3", "score": 9}])
        self.assertEqual(self.main("select", str(first), "--run", run_id), 0)
        self.assertEqual(self.main("select", str(second), "--run", run_id), 0)
        self.assertEqual(sorted(self.state.selection(run_id)), ["t:1", "t:2", "t:3"])
        self.assertEqual(self.main("mark-sent", "--run", run_id), 0)
        self.assertEqual(len([c for c in items if lf.is_seen(c, self.state.seen())]), 3)


class RunRecoveryTests(Base):  # F5, F6 (A7)
    def test_run_id_is_announced_before_collect_works(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(lf, "cmd_collect", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            lf.main(["--config", str(HERE.parent / "config.json"), "--state-dir", str(self.state.dir), "collect"])
        self.assertIn('"run"', err.getvalue())

    def test_status_shows_the_run_holding_the_lock(self):
        run_id, _ = self.state.start_run(time.time(), 5400)
        self.assertEqual(lf.cmd_status(self.state)["run_in_progress"]["run_id"], run_id)

    def test_run_dated_in_the_future_is_treated_as_abandoned(self):
        self.state.start_run(time.time() + 365 * 86400, 5400)
        _, took_over = self.state.start_run(time.time(), 5400)
        self.assertTrue(took_over)


class WorkerTests(unittest.TestCase):  # F7, F8, F9 (A8)
    def setUp(self):
        self.cfg = cfg()
        self.cfg["http"]["timeout_seconds"] = 20
        self.cfg["http"]["request_deadline_seconds"] = LIMIT

    def test_abandoned_connection_is_closed_and_worker_ends(self):
        closed = threading.Event()

        def script(conn, stop):
            """Trickle a body; notice when the client closes its end (recv returns b"" or the socket errors)."""
            conn.settimeout(0.2)
            try:
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
                while not stop.is_set():
                    conn.sendall(b"x")
                    try:
                        if conn.recv(1) == b"":
                            break
                    except TimeoutError:
                        continue
            except OSError:
                pass
            closed.set()

        server = LocalServer(script)
        self.addCleanup(server.stop.set)
        client = lf.HttpClient(self.cfg, sleep=lambda s: None)
        with mock.patch.object(lf.http.client, "HTTPSConnection", server.connection_class()), \
                self.assertRaises(TimeoutError):
            client.get("https://slow.example/1")
        self.assertTrue(closed.wait(LIMIT + SLACK), "the server never saw the abandoned connection close")
        deadline = time.monotonic() + LIMIT + SLACK
        while time.monotonic() < deadline and any(t.name == f"leadfinder-http-{id(client)}" for t in threading.enumerate()):
            time.sleep(0.05)
        self.assertFalse(any(t.name == f"leadfinder-http-{id(client)}" for t in threading.enumerate()), "worker still running")

    def test_bug_in_the_worker_surfaces_unchanged(self):
        client = lf.HttpClient(self.cfg, sleep=lambda s: None)
        with mock.patch.object(lf.HttpClient, "_fetch", side_effect=RuntimeError("a bug")), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(RuntimeError, "a bug"):
            client.get("https://x.example/1")


class RateValidationTests(Base):  # F10 (A4)
    def test_every_exchange_rate_must_be_a_positive_number(self):
        for bad in ("x", 0, -1, True):
            raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
            raw["budget"]["fx_to_usd"]["EUR"] = bad
            with self.assertRaisesRegex(lf.InputError, "EUR"):
                lf.load_config(self.write("bad.json", raw))


if __name__ == "__main__":
    unittest.main()
