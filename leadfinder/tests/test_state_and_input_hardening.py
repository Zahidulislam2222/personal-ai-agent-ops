"""Tests for damaged state, cross-posts, report safety, input and HTTP hardening, and the installer.
Synthetic data only; no network.
"""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import install_into_nod as inst
from test_leadfinder import NOW, Base, cfg, iso

import leadfinder as lf

LONG_BODY = ("We need a developer to build an AI agent that reads our support inbox, drafts replies in Gmail "
             "and updates the CRM record for every customer conversation")


class DamagedStateTests(Base):  # finding 2 (A7, A5)
    def test_next_run_refuses_to_start_from_empty_memory(self):
        state_dir = self.dir / "state"
        state_dir.mkdir(exist_ok=True)
        (state_dir / "seen.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(lf.StateError):
            self.state.seen()
        self.assertFalse((state_dir / "seen.json").exists())
        with self.assertRaisesRegex(lf.StateError, "damaged"):
            self.state.seen()  # the second run must not silently use empty memory
        with mock.patch("sys.stdout"):
            self.assertEqual(lf.main(["--state-dir", str(state_dir), "status"]), 3)

    def test_owner_can_start_fresh_by_deleting_damaged_file(self):
        state_dir = self.dir / "state"
        state_dir.mkdir(exist_ok=True)
        (state_dir / "seen.json.damaged-1").write_text("{broken", encoding="utf-8")
        (state_dir / "seen.json.damaged-1").unlink()
        self.assertEqual(self.state.seen(), {})


class CrossPostTests(Base):  # finding 4 (A5)
    def add(self, name, posts):
        return lf.cmd_add(self.cfg, self.state, self.write(name, posts), NOW)

    def test_same_body_with_different_titles_and_sites_is_caught(self):
        first = self.add("a.json", [{"source": "linkedin", "url": "https://linkedin.example/p/1", "title": "Hiring now",
                                     "text": LONG_BODY, "posted_at": iso(1)}])
        lf.cmd_mark_sent(self.cfg, self.state, [first["results"][0]["id"]], NOW)
        out = self.add("b.json", [{"source": "facebook", "url": "https://facebook.example/groups/9/posts/2",
                                   "title": "AI agent help wanted", "text": LONG_BODY + " Thanks!", "posted_at": iso(2)}])
        self.assertEqual(out["results"][0]["result"], "already sent before")

    def test_facebook_session_parameters_do_not_change_the_link(self):
        a = "https://www.facebook.com/groups/1/posts/2/?__cft__[0]=AZX&__tn__=%2CO%2CP-R&rcm=1"
        b = "https://facebook.com/groups/1/posts/2?__cft__[0]=QQQ&__tn__=-R&mibextid=abc"
        self.assertEqual(lf.canonical_url(a), lf.canonical_url(b))

    def test_link_match_alone_and_text_match_alone_both_dedupe(self):
        first = self.add("a.json", [{"source": "web", "url": "https://site.example/job/7", "title": "Website build",
                                     "text": "Need a website for a bakery", "posted_at": iso(1)}])
        lf.cmd_mark_sent(self.cfg, self.state, [first["results"][0]["id"]], NOW)
        same_link = self.add("b.json", [{"source": "other", "url": "https://site.example/job/7/?utm_source=x",
                                         "title": "Different", "text": "Different words entirely about a website",
                                         "posted_at": iso(1)}])
        self.assertEqual(same_link["results"][0]["result"], "already sent before")
        second = self.add("c.json", [{"source": "web", "url": "https://one.example/a", "title": "t",
                                      "text": LONG_BODY, "posted_at": iso(1)}])
        lf.cmd_mark_sent(self.cfg, self.state, [second["results"][0]["id"]], NOW)
        same_text = self.add("d.json", [{"source": "web", "url": "https://two.example/b", "title": "t2",
                                         "text": LONG_BODY, "posted_at": iso(1)}])
        self.assertEqual(same_text["results"][0]["result"], "already sent before")

    def test_short_bodies_get_no_text_key(self):
        self.assertIsNone(lf.fingerprint("Need a website"))


class RulesAndHashesTests(Base):  # findings 5 and 6
    def test_collect_writes_rules_from_config(self):
        self.collect()
        rules = self.state.candidates()["rules"]
        self.assertEqual(rules["floor_usd_per_hour"], self.cfg["budget"]["floor_usd_per_hour"])
        self.assertEqual(rules["fixed_min_usd"], self.cfg["budget"]["fixed_min_usd"])
        self.assertEqual(rules["min_leads"], self.cfg["min_leads"])

    def test_playbook_uses_rules_not_numbers(self):
        playbook = (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8")
        for name in ("floor_usd_per_hour", "fixed_min_usd", "min_leads", "max_text_chars"):
            self.assertIn(f"rules.{name}", playbook)
        self.assertNotIn("USD 25", playbook)
        self.assertNotIn("USD 100", playbook)

    def test_status_reports_file_hashes(self):
        out = lf.cmd_status(self.state)
        for name in lf.REPORTED_FILES:
            self.assertEqual(out["sha256"][name], hashlib.sha256((HERE.parent / name).read_bytes()).hexdigest())


class ReportSafetyTests(Base):  # finding 7 (A11)
    def test_encoded_slack_controls_are_neutralised(self):
        text = lf.clean_text("&lt;!channel&gt; Apply &lt;https://phish.example|here&gt; &amp;lt;b&amp;gt;", 300)
        safe = lf._safe(text + " @here @everyone")
        for bad in ("<!channel>", "<https://", "@here", "@everyone"):
            self.assertNotIn(bad, safe)

    def test_entities_decoded_and_encoded_tags_removed(self):
        self.assertEqual(lf.clean_text("Tom &amp; Jerry &lt;b&gt;bold&lt;/b&gt; site", 300), "Tom & Jerry bold site")

    def test_report_neutralises_title_reason_and_notes(self):
        item = lf.annotate({"id": "t:1", "source": "t", "url": "https://t.example/1", "title": "<!here> Need site",
                            "text": "x", "posted_at": iso(1), "budget": None}, NOW)
        self.state.save_candidates({"collected_at": lf.iso(NOW), "candidates": [item], "sources": {}})
        p = self.write("j.json", [{"id": "t:1", "score": 5, "reason": "ping @channel <https://evil.example|x>"}])
        report = lf.cmd_select(self.cfg, self.state, p, ["<!everyone> note"])["report"]
        self.assertNotIn("<", report)
        self.assertNotIn("@channel", report)


class InputHardeningTests(Base):  # findings 8, 9, 10, 11, 13
    def test_future_posts_dropped(self):
        item = {"id": "s:1", "source": "s", "url": "https://x.example/1", "title": "Need a website", "text": "",
                "posted_at": iso(-48), "budget": None}
        self.assertEqual(lf.drop_reason(self.cfg, item, NOW), "posting time in the future")

    def test_extreme_or_odd_times_are_unknown(self):
        for value in ("99999999999999999999", 10**20, -5, True, "not a date", "Mon, 99 Foo 9999"):
            self.assertIsNone(lf.to_ts(value), value)

    def test_add_survives_extreme_time(self):
        p = self.write("in.json", [{"source": "web", "url": "https://x.example/1", "title": "Need a website",
                                    "text": "website", "posted_at": "99999999999999999999"}])
        out = lf.cmd_add(self.cfg, self.state, p, NOW)
        self.assertEqual(out["results"][0]["result"], "dropped: no posting time")

    def test_window_label_follows_config(self):
        self.assertEqual(lf._window_label("3h", 3), "last 3 hours")
        self.assertEqual(lf._window_label("6h", 3), "widened to 6 hours")
        self.assertEqual(lf._window_label("720h", 6), "widened to 30 days")

    def test_non_integer_windows_rejected(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        raw["windows_hours"] = [6, 24.5]
        with self.assertRaises(lf.InputError):
            lf.load_config(self.write("bad.json", raw))

    def test_select_rejects_bad_ids_and_scores(self):
        item = lf.annotate({"id": "t:1", "source": "t", "url": "https://t.example/1", "title": "Need site",
                            "text": "x", "posted_at": iso(1), "budget": None}, NOW)
        self.state.save_candidates({"collected_at": lf.iso(NOW), "candidates": [item], "sources": {}})
        bad = [{"id": ["t:1"], "score": 5}, {"id": "t:1", "score": True}, {"id": "t:1", "score": float("nan")},
               {"id": "t:1", "score": float("inf")}, {"id": "t:1", "score": 11}, {"id": "t:1", "score": 0}]
        p = self.dir / "j.json"
        p.write_text(json.dumps(bad), encoding="utf-8")
        out = lf.cmd_select(self.cfg, self.state, p)
        self.assertEqual(out["selected_ids"], [])
        self.assertEqual(len(out["unknown_ids"]), len(bad))

    def test_report_written_atomically_with_unix_newlines(self):
        path = self.state.save_report("line 1\nline 2\n")
        self.assertEqual(path.read_bytes(), b"line 1\nline 2\n")
        self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_bad_keyword_pattern_is_a_config_error(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        raw["keywords"]["drop"].append("(unclosed")
        with self.assertRaises(lf.InputError):
            lf.load_config(self.write("bad.json", raw))


class HttpHardeningTests(unittest.TestCase):  # finding 12 (A8)
    def setUp(self):
        self.cfg = cfg()

    def fake(self, responses, conns=None):
        class Resp:
            def __init__(self, status, body=b"", location=None):
                self.status, self.body, self.location = status, body, location

            def getheader(self, name):
                return self.location if name == "Location" else None

            def read(self, n):
                out, self.body = self.body[:n], self.body[n:]
                return out

            read1 = read

        class Conn:
            sock = None

            def __init__(self, host, *a, **k):
                if conns is not None:
                    conns.append(host)

            def connect(self):
                pass

            def request(self, *a, **k):
                pass

            def getresponse(self):
                status, body, location = responses.pop(0)
                return Resp(status, body, location)

            def close(self):
                pass

        return Conn

    def test_redirect_to_another_host_refused(self):
        client = lf.HttpClient(self.cfg, sleep=lambda s: None)
        with mock.patch.object(lf.http.client, "HTTPSConnection", self.fake([(302, b"", "https://evil.example/x")])), \
                self.assertRaisesRegex(ValueError, "another host"):
            client.get("https://good.example/a")

    def test_same_host_redirect_followed(self):
        client = lf.HttpClient(self.cfg, sleep=lambda s: None)
        conn = self.fake([(301, b"", "/c/jobs-freelance/13.json"), (200, b"{}", None)])
        with mock.patch.object(lf.http.client, "HTTPSConnection", conn):
            self.assertEqual(client.get("https://forum.example/c/jobs/13.json"), b"{}")

    def test_polite_delay_between_requests_to_same_host(self):
        waits: list[float] = []
        client = lf.HttpClient(self.cfg, sleep=waits.append)
        conn = self.fake([(200, b"a", None), (200, b"b", None)])
        with mock.patch.object(lf.http.client, "HTTPSConnection", conn):
            client.get("https://same.example/1")
            client.get("https://same.example/2")
        self.assertEqual(len(waits), 1)
        self.assertGreater(waits[0], 0)
        self.assertLessEqual(waits[0], self.cfg["http"]["delay_between_requests_seconds"])

    # The whole-response deadline is tested against a real trickling socket in test_filters_locks_and_deadlines.py.


class NormalizationTests(Base):  # finding 18 (A2 for every adapter)
    def test_every_adapter_fills_the_same_fields(self):
        self.collect()
        by_source = {}
        for c in self.state.candidates()["candidates"]:
            by_source.setdefault(c["source"].split("-")[0], c)
        self.assertEqual(set(by_source), {"freelancer", "forum", "hackernews", "rss", "himalayas"})
        for c in by_source.values():
            self.assertTrue(c["url"].startswith("https://"), c)
            self.assertTrue(c["title"], c)
            self.assertRegex(c["posted_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            self.assertIsInstance(c["age_hours"], float)
            self.assertNotIn("<", c["title"] + c["text"])
        self.assertEqual(by_source["forum"]["url"], "https://community.n8n.io/t/t-11/11")
        self.assertEqual(by_source["hackernews"]["url"], "https://news.ycombinator.com/item?id=900")


class InstallerTests(unittest.TestCase):  # finding 16/18
    def test_messages_embed_the_exact_instruction(self):
        instruction = inst.schedule_part("INSTRUCTION")
        self.assertIn("mark-sent", instruction)
        for update in (False, True):
            msg = inst.chat_message(update)
            self.assertIn(instruction, msg)
            self.assertIn("complete JSON output", msg)
        self.assertIn(inst.schedule_part("TIMING"), inst.chat_message(False))
        self.assertIn("Keep its name and timing", inst.chat_message(True))

    def test_multipart_carries_file_bytes_unchanged(self):
        path = HERE.parent / "config.json"
        body = inst.multipart(path, "B0UNDARY")
        self.assertIn(path.read_bytes(), body)
        self.assertTrue(body.startswith(b"--B0UNDARY\r\n"))
        self.assertTrue(body.endswith(b"\r\n--B0UNDARY--\r\n"))

    def test_local_hashes_match_files(self):
        for name, digest in inst.local_hashes().items():
            self.assertEqual(digest, hashlib.sha256((HERE.parent / name).read_bytes()).hexdigest())

    def test_refuses_plain_http(self):
        with self.assertRaises(SystemExit):
            inst.Nod("http://nod.example", "t", 5)

    def test_dry_run_contacts_nothing(self):
        with mock.patch.object(inst.http.client, "HTTPSConnection") as conn, mock.patch("sys.stdout"):
            self.assertEqual(inst.main(["--update", "--dry-run"]), 0)
        conn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
