"""Tests for HTTP time limits against a real local server, the run lock and keywords.
Synthetic data only; the HTTP tests use a local server on 127.0.0.1.

The time-limit tests use the real http.client connection and response classes (only the TLS layer is left out),
so "Connection: close" responses, missing lengths and slow connects behave as they do in production.
"""

from __future__ import annotations

import http.client
import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import install_into_nod as inst
from test_leadfinder import NOW, Base, FakeClient, cfg, iso

import leadfinder as lf

LIMIT = 1.0
SLACK = 0.8  # allowed overrun for thread start and scheduling


class LocalServer:
    """Accepts one connection on 127.0.0.1, reads the request, then runs `script(conn, stop)`."""

    def __init__(self, script):
        self.stop = threading.Event()
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._run, args=(script,), daemon=True).start()

    def _run(self, script):
        with self.srv:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            with conn:
                data = b""
                while b"\r\n\r\n" not in data:
                    chunk = conn.recv(1024)
                    if not chunk:
                        return
                    data += chunk
                try:
                    script(conn, self.stop)
                except OSError:
                    return

    def connection_class(self, slow_connect: float = 0.0):
        port = self.port

        class Local(http.client.HTTPConnection):
            def __init__(self, host, _port=None, timeout=None):
                super().__init__("127.0.0.1", port, timeout=timeout)

            def connect(self):
                if slow_connect:
                    time.sleep(slow_connect)  # stands in for slow DNS, connect or TLS handshake
                super().connect()

        return Local


def trickle(header: bytes, count: int):
    def script(conn, stop):
        conn.sendall(header)
        for _ in range(count):
            if stop.wait(0.2):
                return
            conn.sendall(b"x")
    return script


class RealServerTimeLimitTests(unittest.TestCase):  # finding 1 (A8)
    def setUp(self):
        self.cfg = cfg()
        self.cfg["http"]["timeout_seconds"] = 20
        self.cfg["http"]["request_deadline_seconds"] = LIMIT
        self.servers: list[LocalServer] = []
        self.addCleanup(lambda: [s.stop.set() for s in self.servers])

    def get(self, script, slow_connect: float = 0.0) -> bytes:
        server = LocalServer(script)
        self.servers.append(server)
        client = lf.HttpClient(self.cfg, sleep=lambda s: None)
        with mock.patch.object(lf.http.client, "HTTPSConnection", server.connection_class(slow_connect)):
            return client.get("https://slow.example/1")

    def assert_cut_off(self, script, slow_connect: float = 0.0) -> None:
        started = time.monotonic()
        with self.assertRaisesRegex(TimeoutError, "longer than"):
            self.get(script, slow_connect)
        self.assertLess(time.monotonic() - started, LIMIT + SLACK)

    def test_keep_alive_body_one_byte_at_a_time(self):
        self.assert_cut_off(trickle(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n", 100))

    def test_connection_close_body_without_length(self):
        self.assert_cut_off(trickle(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n", 100))

    def test_headers_one_byte_at_a_time(self):
        self.assert_cut_off(trickle(b"HTTP/1.1 200 OK\r\nX-Slow: ", 100))

    def test_server_that_never_answers(self):
        self.assert_cut_off(lambda conn, stop: stop.wait(10))

    def test_slow_connect_or_handshake(self):
        self.assert_cut_off(lambda conn, stop: conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"),
                            slow_connect=5)

    def test_body_cut_short_is_an_error(self):  # finding 4
        with self.assertRaisesRegex(ValueError, "ended before"):
            self.get(lambda conn, stop: conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n" + b"x" * 40))

    def test_normal_responses_still_work(self):
        self.assertEqual(self.get(lambda conn, stop: conn.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello")), b"hello")
        self.assertEqual(self.get(lambda conn, stop: conn.sendall(
            b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nbye")), b"bye")


class RunLockTests(Base):  # finding 2 (A5, A7)
    def main(self, *args):
        # a fake network: a broken lock must never let a test reach the real sources
        with mock.patch.object(lf, "HttpClient", lambda c: FakeClient({})):
            return lf.main(["--config", str(HERE.parent / "config.json"), "--state-dir", str(self.state.dir), *args])

    def prepare(self, run_id):
        item = lf.annotate({"id": "t:1", "source": "t", "url": "https://t.example/1", "title": "Need website",
                            "text": "We need a website for our bakery with online orders and delivery booking today",
                            "posted_at": iso(1), "budget": None}, NOW)
        self.state.save_candidates({"collected_at": lf.iso(NOW), "candidates": [item], "sources": {}})
        return self.write("judged.json", [{"id": "t:1", "score": 8, "reason": "fits"}])

    def test_second_run_is_refused_while_the_first_is_working(self):
        self.state.start_run(time.time(), 5400)
        self.assertEqual(self.main("collect"), 4)

    def test_commands_need_this_runs_id(self):
        run_a, _ = self.state.start_run(time.time(), 5400)
        judged = self.prepare(run_a)
        self.assertEqual(self.main("select", str(judged), "--run", "someone-else"), 4)
        self.assertEqual(self.main("select", str(judged), "--run", run_a), 0)

    def test_mark_sent_uses_this_runs_selection(self):
        run_a, _ = self.state.start_run(time.time(), 5400)
        judged = self.prepare(run_a)
        self.assertEqual(self.main("mark-sent", "--run", run_a), 2)  # nothing selected yet
        self.assertEqual(self.main("select", str(judged), "--run", run_a), 0)
        self.assertEqual(self.main("mark-sent", "--run", run_a), 0)
        self.assertTrue(lf.is_seen(self.state.candidates()["candidates"][0], self.state.seen()))

    def test_abandoned_run_is_taken_over_and_then_locked_out(self):
        run_a, _ = self.state.start_run(time.time() - 6000, 5400)
        run_b, took_over = self.state.start_run(time.time(), 5400)
        self.assertTrue(took_over)
        with self.assertRaises(lf.BusyError):
            self.state.check_run(run_a)
        self.state.check_run(run_b)

    def test_a_later_run_cannot_use_an_earlier_runs_selection(self):
        run_a, _ = self.state.start_run(time.time() - 6000, 5400)
        judged = self.prepare(run_a)
        self.assertEqual(self.main("select", str(judged), "--run", run_a), 0)
        run_b, _ = self.state.start_run(time.time(), 5400)
        self.assertEqual(self.main("mark-sent", "--run", run_b), 2)
        self.assertEqual(self.state.seen(), {})

    def test_finish_releases_the_run(self):
        run_a, _ = self.state.start_run(time.time(), 5400)
        self.assertEqual(self.main("finish", "--run", run_a), 0)
        self.assertEqual(self.main("finish", "--run", run_a), 4)
        self.state.start_run(time.time(), 5400)

    def test_failed_collect_releases_the_run(self):
        (self.state.dir / "seen.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.main("collect"), 3)
        self.assertFalse((self.state.dir / ".run").exists())


class KeywordTests(Base):  # finding 3 (A3)
    def item(self, title, text=""):
        return {"id": "s:1", "source": "s", "url": "https://x.example/p/1", "title": title, "text": text,
                "posted_at": iso(1), "budget": None}

    def test_more_real_client_posts_are_kept(self):
        for title, text in [
            ("This is a volunteer management web app we need built", "Paid at $40/h."),
            ("Website for my homework help tutoring business", ""),
            ("LF agency for our Webflow redesign", "Budget $3k."),
            ("I create custom cakes. Want a website for orders", ""),
            ("n8n workflow to chase unpaid work orders", ""),
            ("WordPress site to show free work samples for our studio", ""),
            ("Need a Shopify developer", "This is not unpaid, budget is $500."),
            ("Booking web app for our volunteer opportunities", ""),
        ]:
            self.assertIsNone(lf.drop_reason(self.cfg, self.item(title, text), NOW), title)

    def test_unpaid_and_banned_topics_are_signals(self):
        for title, text, signal in [
            ("Need a website", "This is a volunteer role.", "mentions_unpaid_terms"),
            ("Need a website", "Strictly on a volunteer basis.", "mentions_unpaid_terms"),
            ("Website wanted", "Looking for free help with our site.", "mentions_unpaid_terms"),
            ("Need a website", "This is unpaid.", "mentions_unpaid_terms"),
            ("Do my homework: build a website", "", "avoid_topic"),
        ]:
            item = self.item(title, text)
            self.assertIsNone(lf.drop_reason(self.cfg, item, NOW), title)
            self.assertTrue(lf.add_signals(self.cfg, item)[signal], title)
        self.assertIsNotNone(lf.drop_reason(self.cfg, self.item("[For Hire] web developer", ""), NOW))


class SmallFixTests(Base):
    def test_feed_tag_without_closing_bracket_is_linear(self):  # finding 5
        started = time.monotonic()
        out = lf.parse_feed(b"<item>" + b"<title " * 400_000 + b"</item>", 10)
        self.assertEqual(out[0]["title"], "")
        self.assertLess(time.monotonic() - started, 3)

    def test_budget_given_as_text_does_not_crash(self):  # finding 9
        self.assertEqual(lf._budget({"type": "fixed", "min": "250", "max": 750, "currency": "USD"}), "USD 250-750 fixed")

    def test_text_keys_expire_sooner_than_other_keys(self):  # finding 10
        day = 86400
        old = lf.iso(NOW - (self.cfg["text_key_retention_days"] + 1) * day)
        self.state.save_seen({"txt:aaa": old, "url:bbb": old, "src:1": old})
        self.state.save_candidates({"collected_at": None, "candidates": [], "sources": {}})
        lf.cmd_mark_sent(self.cfg, self.state, [], NOW)
        self.assertEqual(set(self.state.seen()), {"url:bbb", "src:1"})

    def test_text_retention_must_cover_the_largest_window(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        raw["text_key_retention_days"] = 30
        with self.assertRaisesRegex(lf.InputError, "text_key_retention_days"):
            lf.load_config(self.write("bad.json", raw))

    def test_exchange_rates_are_checked(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        del raw["budget"]["fx_to_usd"]
        with self.assertRaisesRegex(lf.InputError, "fx_to_usd"):
            lf.load_config(self.write("bad.json", raw))

    def test_installer_message_names_the_uploaded_files(self):  # finding 7
        message = inst.chat_message(update=True)
        for name in lf.REPORTED_FILES:
            self.assertIn(f"`{name}`", message)
        self.assertIn(f"Save the {len(lf.REPORTED_FILES)} attached files", message)


if __name__ == "__main__":
    unittest.main()
