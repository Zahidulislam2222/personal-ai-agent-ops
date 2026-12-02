"""A mistyped command must never lose leads (runs of 1-2 December 2026 typed "mark-sent --run <id> schema", the helper
refused it and the run stopped with 2 and 5 selected leads undelivered). Stray words are ignored and reported; leads
a run selected but never marked as sent come back in the next run with their judgment. Synthetic data, no network."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_leadfinder import NOW, Base, FakeClient, iso, routes

import leadfinder as lf

HOUR = 3600
SCHEDULE = (HERE.parent / "SCHEDULE.md").read_text(encoding="utf-8")
PLAYBOOK = (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8")


def post(n, hours=2.0, title=None, source="facebook"):
    return {"id": f"{source}:{n}", "source": source, "url": f"https://www.{source}.com/p/{n}",
            "title": title or f"Need a WordPress website for shop {n}", "text": f"We need a website for shop {n}. " * 3,
            "posted_at": iso(hours), "budget": None}


class CarryOverTests(Base):
    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(lf, "HttpClient", lambda c: FakeClient(routes(self.cfg))), \
                mock.patch.object(lf, "now_ts", return_value=NOW), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = lf.main(["--config", str(HERE.parent / "config.json"), "--state-dir", str(self.state.dir), *args])
        text = out.getvalue().strip()
        return code, (json.loads(text) if text.startswith("{") else text), err.getvalue()

    def run_with_selection(self, items, scores):
        """A run that has collected `items` and selected them; returns its run id."""
        cands = [lf.annotate(lf.add_signals(self.cfg, dict(i)), NOW) for i in items]
        self.state.save_candidates({"collected_at": lf.iso(NOW), "candidates": cands, "sources": {}})
        run_id, _ = self.state.start_run(NOW, 5400)
        judged = self.write("judged.json", [{"id": i["id"], "title": i["title"], "score": s, "reason": f"fits {i['id']}"}
                                            for i, s in zip(items, scores, strict=True)])
        code, out, _ = self.main("select", str(judged), "--run", run_id)
        self.assertEqual(code, 0, out)
        return run_id

    def collect(self):
        code, out, _ = self.main("collect")
        self.assertEqual(code, 0, out)
        return out

    # stray words ----------------------------------------------------------------------------------------------
    def test_stray_words_after_a_command_are_ignored_and_reported(self):
        run_id = self.run_with_selection([post(1), post(2)], [7, 6])
        code, out, _ = self.main("mark-sent", "--run", run_id, "schema")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["marked"], 2)
        self.assertEqual(out["ignored_arguments"], ["schema"])
        code, out, _ = self.main("finish", "--run", run_id, "schema_unused_placeholder", "changedPath")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["finished"])
        self.assertEqual(out["ignored_arguments"], ["schema_unused_placeholder", "changedPath"])
        code, out, _ = self.main("status", "schema")
        self.assertEqual((code, out["ignored_arguments"]), (0, ["schema"]))

    def test_a_command_without_stray_words_reports_none(self):
        run_id = self.run_with_selection([post(1)], [7])
        code, out, _ = self.main("mark-sent", "--run", run_id)
        self.assertEqual(code, 0)
        self.assertNotIn("ignored_arguments", out)

    def test_the_run_id_is_still_checked_strictly(self):
        run_id = self.run_with_selection([post(1)], [7])
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
            lf.main(["--state-dir", str(self.state.dir), "mark-sent", "schema"])  # no --run at all
        self.assertEqual(caught.exception.code, 2)
        code, _out, _ = self.main("mark-sent", "--run", run_id + "x", "schema")
        self.assertEqual(code, 4)
        self.assertEqual(self.state.seen(), {})

    # carry-over -----------------------------------------------------------------------------------------------
    def test_a_run_that_never_marked_its_leads_hands_them_to_the_next_run(self):
        items = [post(1), post(2, 3.0)]
        run_id = self.run_with_selection(items, [8, 6])
        code, out, _ = self.main("finish", "--run", run_id)  # mark-sent failed: the run stopped here
        self.assertEqual((code, out["undelivered"]), (0, 2))
        self.assertIn("next run offers them again", out["note"])
        out = self.collect()
        self.assertEqual(out["carried_over"], 2)
        data = self.state.candidates()
        carried = {c["id"]: c for c in data["candidates"] if c.get("carried_over")}
        self.assertEqual(set(carried), {"facebook:1", "facebook:2"})
        self.assertEqual({j["id"]: j["score"] for j in data["carried_judgments"]}, {"facebook:1": 8, "facebook:2": 6})
        self.assertEqual(carried["facebook:1"]["age_hours"], 2.0)  # worked out again for this run
        code, sel, _ = self.main("select", str(self.write("none.json", [])), "--run", out["run"])  # nothing new judged
        self.assertEqual(code, 0, sel)
        self.assertEqual(sel["selected_ids"][:2], ["facebook:1", "facebook:2"])
        self.assertIn("(found by an earlier run that could not deliver it)", sel["report"])
        self.assertEqual(self.main("mark-sent", "--run", out["run"])[0], 0)
        code, fin, _ = self.main("finish", "--run", out["run"])
        self.assertNotIn("undelivered", fin)
        self.assertEqual(self.state.undelivered(), [])
        self.assertEqual(self.collect()["carried_over"], 0)  # delivered once, never again

    def test_marked_leads_are_not_carried(self):
        run_id = self.run_with_selection([post(1)], [8])
        self.assertEqual(self.main("mark-sent", "--run", run_id)[0], 0)
        self.assertEqual(self.main("finish", "--run", run_id)[0], 0)
        self.assertEqual(self.state.undelivered(), [])
        self.assertEqual(self.collect()["carried_over"], 0)

    def test_an_abandoned_run_also_hands_its_leads_on(self):
        self.run_with_selection([post(1)], [8])  # never finished: the next collect takes over the stale lock
        state_run = json.loads((self.state.dir / ".run").read_text(encoding="utf-8"))
        state_run["started"] = lf.iso(NOW - 3 * HOUR)
        (self.state.dir / ".run").write_text(json.dumps(state_run), encoding="utf-8")
        out = self.collect()
        self.assertTrue(out["took_over_abandoned_run"])
        self.assertEqual(out["carried_over"], 1)

    def test_carried_leads_still_follow_the_rules(self):
        items = [post(1), post(2, 14 * 24 + 1), post(3, title="Full-time WordPress developer, monthly salary"),
                 post(4)]
        leads = [{**lf.annotate(lf.add_signals(self.cfg, dict(i)), NOW), "score": 8, "reason": "fits"} for i in items]
        self.state.save_selection("earlier-run", [i["id"] for i in items], leads)  # as select stores them
        self.assertEqual(len(self.state.undelivered()), 4)
        seen = self.state.seen()
        seen.update({k: lf.iso(NOW) for k in lf.annotate(dict(post(4)), NOW)["keys"]})  # sent by another way
        self.state.save_seen(seen)
        out = self.collect()
        carried = [c["id"] for c in self.state.candidates()["candidates"] if c.get("carried_over")]
        self.assertEqual(carried, ["facebook:1"])  # too old, now a dropped title, already sent: left out
        self.assertEqual(out["carried_over"], 1)

    def test_a_lead_found_again_keeps_one_copy_and_its_judgment(self):
        cfg_routes = routes(self.cfg)
        forum_url = self.cfg["sources"]["discourse"]["forums"][0]["url"]
        first = self.collect()  # find the forum's live candidate ids
        self.main("finish", "--run", first["run"])
        live = [c for c in self.state.candidates()["candidates"] if c["source"].startswith("forum")]
        self.assertTrue(live, cfg_routes[forum_url])
        lead = {k: live[0][k] for k in ("id", "source", "url", "title", "text", "posted_at", "budget")}
        run_id = self.run_with_selection([lead], [9])
        self.main("finish", "--run", run_id)
        self.collect()
        data = self.state.candidates()
        copies = [c for c in data["candidates"] if c["id"] == lead["id"]]
        self.assertEqual(len(copies), 1)
        self.assertTrue(copies[0]["carried_over"])
        self.assertEqual([j["id"] for j in data["carried_judgments"]], [lead["id"]])

    def test_a_new_judgment_of_a_carried_lead_keeps_the_higher_score(self):
        run_id = self.run_with_selection([post(1), post(2)], [4, 9])
        self.main("finish", "--run", run_id)
        run = self.collect()["run"]
        code, sel, _ = self.main("select", str(self.write("j.json", [
            {"id": "facebook:1", "title": post(1)["title"], "score": 10, "reason": "better now"}])), "--run", run)
        self.assertEqual(code, 0, sel)
        self.assertEqual(sel["selected_ids"][0], "facebook:1")
        self.assertIn("better now", sel["report"])

    def test_carried_leads_are_kept_outside_the_candidate_cap(self):
        run_id = self.run_with_selection([post(1)], [8])
        self.main("finish", "--run", run_id)
        self.cfg["max_candidates"] = 1
        with mock.patch.object(lf, "load_config", return_value=self.cfg):
            out = self.collect()
        self.assertEqual(out["carried_over"], 1)
        self.assertIn("facebook:1", [c["id"] for c in self.state.candidates()["candidates"]])

    def test_damaged_or_old_selection_files_carry_nothing(self):
        path = self.state.dir / "selection.json"
        for content in ["{not json", json.dumps({"run": "r", "ids": ["a"]}),  # the format before 2 December
                        json.dumps({"run": "r", "ids": ["a"], "leads": "x", "marked": False}),
                        json.dumps({"run": "r", "ids": ["a"], "leads": [post(1)], "marked": True})]:
            path.write_text(content, encoding="utf-8")
            self.assertEqual(self.state.undelivered(), [], content)
        path.write_text(json.dumps({"run": "r", "ids": ["a"], "marked": False,
                                    "leads": [{"id": "x"}, 5, {**post(1), "keys": ["facebook:1"], "score": 99}]}),
                        encoding="utf-8")
        self.assertEqual(self.collect()["carried_over"], 0)  # incomplete, not a dict, invalid score

    def test_selection_keeps_only_what_a_later_run_needs(self):
        run_id = self.run_with_selection([post(1)], [8])
        stored = json.loads((self.state.dir / "selection.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["marked"], False)
        self.assertEqual(set(stored["leads"][0]) - set(lf.CARRY_FIELDS), set())
        self.assertEqual(stored["leads"][0]["score"], 8)
        self.assertEqual(stored["run"], run_id)

    def test_carried_leads_are_kept_whatever_the_window(self):
        """Review finding: two fresh leads under 6 hours used to fill the 6-hour window and push the carried ones
        out, and the next select replaced the selection, so they were gone for good."""
        run_id = self.run_with_selection([post(1, 30.0), post(2, 31.0)], [9, 9])
        self.main("finish", "--run", run_id)
        run = self.collect()["run"]
        fresh = [post(3, 1.0), post(4, 1.0), post(5, 1.0), post(6, 1.0)]
        self.state.save_candidates({**self.state.candidates(), "candidates": self.state.candidates()["candidates"]
                                    + [lf.annotate(lf.add_signals(self.cfg, dict(i)), NOW) for i in fresh]})
        judged = self.write("j.json", [{"id": i["id"], "title": i["title"], "score": 6, "reason": "fits"} for i in fresh])
        code, sel, _ = self.main("select", str(judged), "--run", run)
        self.assertEqual(code, 0, sel)
        self.assertEqual(sel["window"], "6h")
        self.assertEqual(sel["selected_ids"][:2], ["facebook:1", "facebook:2"])
        self.assertEqual(len(sel["selected_ids"]), self.cfg["max_leads"])  # the cap still holds
        self.assertTrue(sel["report"].startswith(
            f"Lead finder: {self.cfg['max_leads']} new leads (last 6 hours, 2 of them found by an earlier run)"))

    def test_a_carried_lead_wins_over_a_post_sharing_its_body(self):
        run_id = self.run_with_selection([post(1)], [8])
        self.main("finish", "--run", run_id)
        run = self.collect()["run"]
        template = {**post(9, 1.0), "text": post(1)["text"]}
        self.state.save_candidates({**self.state.candidates(), "candidates": self.state.candidates()["candidates"]
                                    + [lf.annotate(lf.add_signals(self.cfg, dict(template)), NOW)]})
        judged = self.write("j.json", [{"id": "facebook:9", "title": template["title"], "score": 9, "reason": "fits"}])
        code, sel, _ = self.main("select", str(judged), "--run", run)
        self.assertEqual(code, 0, sel)
        self.assertIn("facebook:1", sel["selected_ids"])
        self.assertNotIn("facebook:9", sel["selected_ids"])  # the same body counts once

    def test_a_judgment_of_score_0_leaves_a_carried_lead_out(self):
        run_id = self.run_with_selection([post(1), post(2)], [9, 8])
        self.main("finish", "--run", run_id)
        run = self.collect()["run"]
        judged = self.write("j.json", [{"id": "facebook:1", "title": post(1)["title"], "score": 0,
                                        "reason": "the post now says the role is filled"},
                                       {"id": "facebook:2", "title": "Another post's title", "score": 0}])
        code, sel, _ = self.main("select", str(judged), "--run", run)
        self.assertEqual(code, 0, sel)
        self.assertEqual(sel["rejected_ids"], ["facebook:1"])
        self.assertNotIn("facebook:1", sel["selected_ids"])
        self.assertIn("facebook:2", sel["selected_ids"])  # a 0 written for another post's title rejects nothing
        self.assertEqual(sel["title_mismatch_ids"], [])
        self.assertEqual([i["id"] for i in self.state.undelivered()], ["facebook:2"])

    def test_a_carried_lead_found_again_under_another_id_passes_on_its_judgment(self):
        run_id = self.run_with_selection([post(1)], [9])
        self.main("finish", "--run", run_id)
        again = {**post(1), "id": "web:found-again", "source": "web"}  # the same link, found by another source
        self.collect()
        ranked = [lf.annotate(lf.add_signals(self.cfg, dict(again)), NOW)]
        judgments = lf.carry_over(self.cfg, ranked, self.state.undelivered(), {}, NOW)
        self.assertEqual([c["id"] for c in ranked], ["web:found-again"])  # one copy
        self.assertTrue(ranked[0]["carried_over"])
        self.assertEqual([(j["id"], j["score"]) for j in judgments], [("web:found-again", 9)])
        template = {**post(7), "text": post(1)["text"]}  # another post with the same body: both stay
        ranked = [lf.annotate(lf.add_signals(self.cfg, dict(template)), NOW)]
        judgments = lf.carry_over(self.cfg, ranked, self.state.undelivered(), {}, NOW)
        self.assertEqual([c["id"] for c in ranked], ["facebook:7", "facebook:1"])
        self.assertNotIn("carried_over", ranked[0])
        self.assertEqual([j["id"] for j in judgments], ["facebook:1"])

    def test_a_carried_poster_page_lead_found_again_by_id_keeps_one_copy(self):
        lead = {**post(1), "poster_link": True}  # a poster's page has no link key, so only the id matches
        self.state.save_selection("earlier-run", ["facebook:1"], [{**lf.annotate(dict(lead), NOW), "score": 8}])
        ranked = [lf.annotate(lf.add_signals(self.cfg, dict(lead)), NOW)]
        judgments = lf.carry_over(self.cfg, ranked, self.state.undelivered(), {}, NOW)
        self.assertEqual([c["id"] for c in ranked], ["facebook:1"])
        self.assertTrue(ranked[0]["carried_over"])
        self.assertEqual([j["id"] for j in judgments], ["facebook:1"])

    def test_two_stored_records_of_one_post_are_carried_once(self):
        record = {**lf.annotate(dict(post(1)), NOW), "score": 8, "reason": "fits"}
        self.state.save_selection("earlier-run", ["facebook:1"], [record, {**record, "score": 6}])
        out = self.collect()
        self.assertEqual(out["carried_over"], 1)
        data = self.state.candidates()
        self.assertEqual([j["score"] for j in data["carried_judgments"]], [8])
        self.assertEqual(len([c for c in data["candidates"] if c["id"] == "facebook:1"]), 1)

    def test_carried_budgets_still_meet_the_floor(self):
        low = {**post(1), "budget": {"type": "hourly", "min": 5, "max": 5, "currency": "USD", "max_usd": 5.0}}
        fine = {**post(2), "budget": {"type": "fixed", "min": 900, "max": 900, "currency": "USD", "max_usd": 900.0}}
        self.state.save_selection("earlier-run", ["facebook:1", "facebook:2"],
                                  [{**lf.annotate(dict(i), NOW), "score": 8, "reason": "fits"} for i in (low, fine)])
        self.collect()
        self.assertEqual([c["id"] for c in self.state.candidates()["candidates"] if c.get("carried_over")],
                         ["facebook:2"])

    def test_damaged_carried_fields_never_stop_a_run(self):
        good = {**post(1), "score": 8, "reason": "fits"}
        records = [{**good, "budget": "x"}, {**good, "budget": {"max_usd": "5"}}, {**good, "budget": {"max": True}},
                   {**good, "url": "javascript:alert(1)"}, {**good, "posted_at": "not a date"},
                   {**post(2), "title": "T" * 2_000_000, "text": "x" * 2_000_000, "bids": "many",
                    "poster_link": "yes", "score": 7, "reason": "r" * 5000}]
        self.state.save_selection("earlier-run", ["a"], [])
        path = self.state.dir / "selection.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**data, "leads": records}), encoding="utf-8")
        out = self.collect()
        self.assertEqual(out["carried_over"], 1)  # only the oversized record is usable, cut to size
        data = self.state.candidates()
        lead = next(c for c in data["candidates"] if c.get("carried_over"))
        self.assertEqual((len(lead["title"]), len(lead["text"])), (300, self.cfg["max_text_chars"]))
        self.assertIsNone(lead["bids"])  # "many" is not a count
        self.assertNotIn("poster_link", lead)
        self.assertEqual(len(data["carried_judgments"][0]["reason"]), 300)

    def test_finish_counts_leads_still_waiting_from_an_earlier_run(self):
        run_id = self.run_with_selection([post(1)], [8])
        self.main("finish", "--run", run_id)
        run = self.collect()["run"]  # this run stops before select
        code, out, _ = self.main("finish", "--run", run)
        self.assertEqual((code, out["undelivered"]), (0, 1))
        self.assertEqual(self.collect()["carried_over"], 1)

    def test_a_misspelt_option_still_fails(self):
        run_id = self.run_with_selection([post(1)], [8])
        for extra in (["--notes", "Skipped: X"], ["--state-dir", "elsewhere"], ["-x"]):
            with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
                lf.main(["--state-dir", str(self.state.dir), "mark-sent", "--run", run_id, *extra])
            self.assertEqual(caught.exception.code, 2, extra)
        self.assertEqual(self.state.seen(), {})

    # instructions ---------------------------------------------------------------------------------------------
    def test_schedule_tells_the_model_to_type_commands_exactly_and_retry(self):
        for words in ["exactly as written", "2>/dev/null", "|| true", "run the corrected command once more",
                      "the next run offers"]:
            self.assertIn(words, SCHEDULE)
        self.assertIn("carried_over", PLAYBOOK)
        self.assertIn("ignored_arguments", PLAYBOOK)


if __name__ == "__main__":
    unittest.main()
