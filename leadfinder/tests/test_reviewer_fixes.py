"""Fixes from the owner's review of six runs (5 December 2026): of about 15 delivered leads one was usable.

Acceptance criteria:
R1  A browser post Nod records as reachable only by private message, or with comments closed or hidden, is dropped
    ("cannot reply from your page"); an unknown reach value or a bad comment count is left out and reported, and
    the post is kept (review finding 5); a post saved without reach is kept and the report says reach was not
    checked.
R2  A post with more comments or replies than reach.max_comments is dropped as crowded; forum topics count their
    replies (posts_count - 1); carried leads are checked again.
R3  The report shows, under each lead, how to reach it and how many already replied, and a proof line when the
    owner has set one for the lead's niche.
R4  A note that says a site asked for sign-in, and a planned site where no search ran, put warnings at the top of
    the report (and in select's output), so a half-empty run never looks like a quiet day.
R5  A post saved with its poster's page is recognised again by that page plus its first words, even when Nod
    copies more or less of its text; a different post by the same poster stays separate unless its first 12 words
    are identical (accepted trade-off; the key expires after the largest window plus 48 hours).
R6  min_leads is 1 (a run widens only when nothing qualified; free slots go to older leads that passed every rule,
    best first, so a weak fresh lead never hides a stronger one); "need a website" is no longer a
    search; the playbook names the hard rejections (bait or fake, personal or in-person work, work that breaks
    another site's terms, unreachable or crowded) and asks Nod to record reach and comments.
Synthetic data only; no network."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_browser_budget import post
from test_leadfinder import NOW, Base, FakeClient, iso, routes, topic

import leadfinder as lf

PLAYBOOK = (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8")
SCHEDULE = (HERE.parent / "SCHEDULE.md").read_text(encoding="utf-8")
SHIPPED = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))


class ReachAndCrowdingTests(Base):
    def add(self, *posts, searched=()):
        self.collect()
        return lf.cmd_add(self.cfg, self.state,
                          self.write("browser.json", {"posts": list(posts), "searched": list(searched)}), NOW)

    def result(self, out, n):
        return next(r for r in out["results"] if f"/p/{n}" in r["url"])["result"]

    def candidate(self, n):
        return next(c for c in self.state.candidates()["candidates"] if c["url"].endswith(f"/p/{n}"))

    def test_posts_the_owner_cannot_answer_from_a_page_are_dropped(self):  # R1
        out = self.add(post(1, reach="message_only"), post(2, reach="closed"), post(3, reach="reply"), post(4))
        self.assertEqual(self.result(out, 1), "dropped: cannot reply from your page (only a private message)")
        self.assertTrue(self.result(out, 2).startswith("dropped: cannot reply from your page (comments closed"))
        self.assertEqual(self.result(out, 3), "added")
        self.assertEqual(self.result(out, 4), "added")
        self.assertEqual(self.candidate(3)["reach"], "reply")
        self.assertEqual(self.candidate(4)["reach"], "unchecked")

    def test_a_misrecorded_reach_or_comment_count_never_costs_the_post(self):  # R1, review finding 5
        out = self.add(post(1, reach="dm"), post(2, reach="unchecked"), post(3, comments=-1), post(4, comments="12"),
                       post(5, comments=True), post(6, comments=2.0))
        self.assertEqual(self.result(out, 1), 'added (reach must be "reply", "message_only" or "closed": left out)')
        self.assertEqual(self.candidate(1)["reach"], "unchecked")
        self.assertEqual(self.result(out, 2), "added")  # the helper's own word for "not recorded"
        for n in (3, 4, 5, 6):
            self.assertEqual(self.result(out, n), "added (comments must be a whole number: left out)", n)
            self.assertNotIn("comments", self.candidate(n))

    def test_a_carried_lead_whose_post_is_now_crowded_is_dropped_by_add(self):  # review finding 4
        self.collect()
        data = self.state.candidates()
        stored = lf.annotate(lf.add_signals(self.cfg, {**post(7), "id": "facebook:old", "budget": None,
                                                       "comments": 2, "reach": "reply"}), NOW)
        stored.pop("link")
        stored["carried_over"] = True
        data["candidates"].append(stored)
        other = {"id": "reddit:other", "title": "another carried lead", "score": 6, "reason": "fits"}
        data["carried_judgments"] = [{"id": "facebook:old", "title": stored["title"], "score": 7, "reason": "fits"},
                                     other]
        self.state.save_candidates(data)
        most = self.cfg["reach"]["max_comments"]
        out = lf.cmd_add(self.cfg, self.state, self.write("b.json", {"posts": [post(7, comments=most + 5)],
                                                                      "searched": []}), NOW)
        self.assertEqual(self.result(out, 7), f"dropped: crowded: {most + 5} comments or replies already "
                                              "(the copy an earlier run chose is dropped too)")
        after = self.state.candidates()
        self.assertNotIn("facebook:old", [c["id"] for c in after["candidates"]])
        self.assertEqual(after["carried_judgments"], [other])  # only the stale lead's judgment goes

    def test_crowded_posts_are_dropped(self):  # R2
        most = self.cfg["reach"]["max_comments"]
        out = self.add(post(1, comments=most), post(2, comments=most + 1), post(3, comments=0))
        self.assertEqual(self.result(out, 1), "added")
        self.assertEqual(self.result(out, 2), f"dropped: crowded: {most + 1} comments or replies already")
        self.assertEqual(self.candidate(3)["comments"], 0)

    def test_forum_topics_count_their_replies(self):  # R2
        most = self.cfg["reach"]["max_comments"]
        forum = self.cfg["sources"]["discourse"]["forums"][0]
        topics = [{**topic(21, "[HIRING] n8n expert for our CRM", 3), "posts_count": most + 1},
                  {**topic(22, "[HIRING] n8n builder for invoices", 3), "posts_count": most + 2},
                  topic(23, "[HIRING] Make scenario fix", 3)]
        lf.cmd_collect(self.cfg, self.state, FakeClient(routes(self.cfg, **{forum["url"]: {"topic_list": {
            "topics": topics}}})), NOW)
        by_title = {c["title"]: c for c in self.state.candidates()["candidates"]}
        self.assertEqual(by_title["[HIRING] n8n expert for our CRM"]["comments"], most)
        self.assertNotIn("[HIRING] n8n builder for invoices", by_title)
        self.assertNotIn("comments", by_title["[HIRING] Make scenario fix"])

    def test_carried_leads_are_checked_again_and_keep_their_reach(self):  # R2
        lead = {"id": "facebook:1", "source": "facebook", "url": "https://www.facebook.com/p/1",
                "title": "Need a WordPress site", "text": "We need a WordPress site for our bakery.",
                "posted_at": iso(2), "budget": None, "score": 7, "reason": "fits", "reach": "reply", "comments": 3}
        item = lf.carried_item(self.cfg, lead)
        self.assertEqual((item["reach"], item["comments"]), ("reply", 3))
        self.assertIsNone(lf.drop_reason(self.cfg, item, NOW))
        crowded = lf.carried_item(self.cfg, {**lead, "comments": self.cfg["reach"]["max_comments"] + 1})
        self.assertTrue(lf.drop_reason(self.cfg, crowded, NOW).startswith("crowded"))
        damaged = lf.carried_item(self.cfg, {**lead, "reach": "anything", "comments": -4})
        self.assertNotIn("reach", damaged)
        self.assertNotIn("comments", damaged)
        self.assertIn("reach", lf.carry_record({**lead}))
        self.assertIn("comments", lf.carry_record({**lead}))


class ReportTests(Base):
    def lead(self, **extra):
        return {"id": "t:1", "source": "facebook", "url": "https://t.example/1", "title": "Need a site", "text": "",
                "age_hours": 2.0, "budget": None, "score": 7.0, "reason": "fits", "keys": ["t:1"], **extra}

    def report(self, *leads, notes=(), warnings=None):
        return lf.format_report(list(leads), "6h", len(leads), {}, list(notes), 1, 6, warnings=warnings)

    def test_reach_and_replies_are_shown_under_each_lead(self):  # R3
        text = self.report(self.lead(reach="reply", comments=4))
        self.assertIn("   Reach: a public reply is possible | 4 comments or replies so far\n", text)
        self.assertIn("Reach: not checked", self.report(self.lead(reach="unchecked")))
        self.assertIn("   1 comment or reply so far\n", self.report(self.lead(comments=1)))
        self.assertNotIn("Reach", self.report(self.lead()))  # free sources: nothing recorded, nothing shown

    def test_proof_line_comes_from_the_owners_config(self):  # R3
        self.assertIn("   Proof: Clinic booking site " + chr(0x2039) + "!here" + chr(0x203A),  # Slack-safe brackets
                      self.report(self.lead(proof="Clinic booking site <!here>")))
        self.assertNotIn("Proof", self.report(self.lead()))

    def test_select_adds_the_proof_of_the_first_niche_that_has_one(self):  # R3
        self.cfg["proof_by_niche"]["wordpress"] = "Bakery shop on WooCommerce (portfolio)"
        cand = lf.annotate(lf.add_signals(self.cfg, {"id": "t:1", "source": "t", "url": "https://t.example/1",
                                                     "title": "Need a WordPress site", "text": "", "budget": None,
                                                     "posted_at": iso(1)}), NOW)
        self.state.save_candidates({"candidates": [cand], "sources": {}})
        out = lf.cmd_select(self.cfg, self.state, self.write("j.json", [{"id": "t:1", "score": 7, "reason": "fits"}]))
        self.assertIn("   Proof: Bakery shop on WooCommerce (portfolio)\n", out["report"])
        self.assertNotIn("proof", self.state.candidates()["candidates"][0])

    def test_sign_in_and_empty_sites_warn_at_the_top(self):  # R4
        plan = {"searches": [{"site": "LinkedIn", "query": "a"}, {"site": "LinkedIn", "query": "b"},
                             {"site": "Facebook", "query": "a"}]}
        searched = [{"site": "LinkedIn", "query": "a", "posts_seen": 6, "wide": False}]
        notes = ["Skipped: LinkedIn (signed out after a browser reset)", "Skipped: Facebook (needs sign-in)",
                 "Skipped: DuckDuckGo (human-verification challenge)"]
        warnings = lf.run_warnings(plan, searched, notes)
        self.assertEqual(warnings, [
            "ACTION NEEDED: sign in again in Nod's browser; until then these searches find nothing:",
            "- Skipped: LinkedIn (signed out after a browser reset)", "- Skipped: Facebook (needs sign-in)",
            "Warning: Facebook: none of its 1 planned searches ran"])
        text = self.report(self.lead(), notes=notes, warnings=warnings)
        self.assertLess(text.index("ACTION NEEDED"), text.index("1. Need a site"))
        self.assertEqual(lf.run_warnings(plan, [*searched, {"site": "Facebook", "query": "a", "posts_seen": 0,
                                                            "wide": True}], notes[2:]), [])

    def test_sign_in_notes_that_need_the_owner(self):  # R4, review finding 2
        for note in ["Skipped: Facebook (needs sign-in)", "Skipped: Facebook (needs sign" + chr(0x2011) + "in)",
                     "Skipped: Facebook (needs sign" + chr(0x2013) + "in)", "Skipped: LinkedIn (needs to log in)",
                     "Skipped: LinkedIn (signed out after a browser reset)", "LinkedIn logged out",
                     "Skipped: X (login wall)", "Skipped: LinkedIn (authwall)", "Skipped: Facebook (sign-in page)",
                     "Skipped: LinkedIn (not signed in)", "Skipped: Facebook (session expired)",
                     "Skipped: LinkedIn (requires signing in)", "Skipped: Facebook (sign-up wall)",
                     "Skipped: Facebook (log in required)", "Skipped: LinkedIn (sign-in needed)",
                     "Facebook: Log in or sign up to view", "Facebook asked me to log in",
                     "Skipped: LinkedIn (you must log in to continue)", "Skipped: LinkedIn (needs the owner to sign in)",
                     "Skipped: LinkedIn (needs re-login)", "Skipped: Facebook (redirected to login)"]:
            self.assertTrue(lf.run_warnings(None, None, [note]), note)

    def test_status_notes_that_mention_signing_in_raise_no_alarm(self):  # R4, review finding 2
        for note in ["LinkedIn: signed in, 3 searches done", "Facebook: logged in fine, all searches read",
                     "Reddit: no login needed", "Craigslist: no sign-in needed", "Reddit: no need to sign in",
                     "LinkedIn worked, did not need to sign in", "Craigslist: didn't need to log in",
                     "Skipped: X (owner decided not to sign in)",
                     "Skipped: DuckDuckGo (human-verification challenge)", "Skipped: Reddit (blocked by network policy)"]:
            self.assertEqual(lf.run_warnings(None, None, [note]), [], note)

    def test_select_reports_its_warnings(self):  # R4
        self.state.save_candidates({"candidates": [], "sources": {}})
        out = lf.cmd_select(self.cfg, self.state, self.write("j.json", []), ["Skipped: LinkedIn (needs sign-in)"])
        self.assertTrue(out["report"].startswith("Lead finder: no new qualifying leads this run\n\nACTION NEEDED"))
        self.assertEqual(len(out["warnings"]), 2)
        self.assertNotIn("Only 0", out["report"])  # review finding 9: an empty run has no shortfall count


class ShippedMinimumTests(Base):  # R6 and review findings 3 and 7: select with the shipped min_leads of 1
    def setUp(self):
        super().setUp()
        self.assertEqual(self.cfg["min_leads"], 1)

    def select(self, ages_and_scores):
        cands = [lf.annotate({"id": f"t:{n}", "source": "t", "url": f"https://t.example/{n}",
                              "title": f"Need website {n}", "text": f"unique text number {n} " * 5,
                              "posted_at": iso(age), "budget": None}, NOW) for n, (age, _) in enumerate(ages_and_scores)]
        self.state.save_candidates({"candidates": cands, "sources": {}})
        judged = [{"id": f"t:{n}", "score": score, "reason": "fits"} for n, (_, score) in enumerate(ages_and_scores)
                  if score is not None]
        return lf.cmd_select(self.cfg, self.state, self.write("j.json", judged))

    def test_one_fresh_lead_keeps_the_first_window_and_is_no_shortfall(self):
        out = self.select([(2, 6)])
        self.assertEqual((out["window"], out["selected_ids"], out["shortfall"]), ("6h", ["t:0"], False))
        self.assertTrue(out["report"].startswith("Lead finder: 1 new lead (last 6 hours)\n"))

    def test_a_stronger_older_lead_is_not_hidden_by_a_weaker_fresh_one(self):
        out = self.select([(2, 5), (10, 9)])
        self.assertEqual(out["window"], "6h")
        self.assertEqual(out["selected_ids"], ["t:1", "t:0"])
        self.assertIn("(last 6 hours, 1 of them posted earlier)", out["report"])

    def test_free_slots_never_exceed_max_leads(self):
        out = self.select([(1, 5)] + [(30 + n, 8) for n in range(8)])
        self.assertEqual(len(out["selected_ids"]), self.cfg["max_leads"])
        self.assertIn("t:0", out["selected_ids"])

    def test_nothing_qualified_is_the_only_shortfall(self):
        out = self.select([(2, None), (40, None)])
        self.assertEqual((out["selected_ids"], out["shortfall"]), ([], True))


class CarriedCrowdingTests(Base):  # review finding 4: a carried lead is checked against this run's copy
    def test_a_carried_forum_lead_now_crowded_is_not_offered_again(self):
        most = self.cfg["reach"]["max_comments"]
        forum = self.cfg["sources"]["discourse"]["forums"][0]
        quiet = {**topic(31, "[HIRING] n8n workflow for our invoices", 3), "posts_count": 11}
        lf.cmd_collect(self.cfg, self.state, FakeClient(routes(self.cfg, **{forum["url"]: {"topic_list": {
            "topics": [quiet]}}})), NOW)
        lead = next(c for c in self.state.candidates()["candidates"] if c["title"] == quiet["title"])
        self.assertEqual(lead["comments"], 10)
        carried = [lf.carry_record({**lead, "score": 8.0, "reason": "fits"})]
        busy = {**quiet, "posts_count": most + 10}
        out = lf.cmd_collect(self.cfg, self.state, FakeClient(routes(self.cfg, **{forum["url"]: {"topic_list": {
            "topics": [busy]}}})), NOW, carried)
        titles = [c["title"] for c in self.state.candidates()["candidates"]]
        self.assertNotIn(quiet["title"], titles)
        self.assertEqual(self.state.candidates().get("carried_judgments", []), [])
        self.assertTrue(out["ok"])

    def test_a_carried_lead_still_quiet_is_offered_again(self):
        forum = self.cfg["sources"]["discourse"]["forums"][0]
        quiet = {**topic(32, "[HIRING] Make scenario for our CRM", 3), "posts_count": 3}
        body = {forum["url"]: {"topic_list": {"topics": [quiet]}}}
        lf.cmd_collect(self.cfg, self.state, FakeClient(routes(self.cfg, **body)), NOW)
        lead = next(c for c in self.state.candidates()["candidates"] if c["title"] == quiet["title"])
        lf.cmd_collect(self.cfg, self.state, FakeClient(routes(self.cfg, **body)), NOW,
                       [lf.carry_record({**lead, "score": 8.0, "reason": "fits"})])
        again = next(c for c in self.state.candidates()["candidates"] if c["title"] == quiet["title"])
        self.assertTrue(again.get("carried_over"))


POSTER = "https://social.example/poster-one"
FIRST = "Who can remove a virus from our company website today, it shows spam pages to every visitor"
OPENING_12 = "who can remove a virus from our company website today it shows"


class PosterRepeatTests(Base):  # R5 and review finding 1; synthetic posters on a reserved domain
    def item(self, text, url=POSTER, title="Need help"):
        return lf.annotate({"id": f"facebook:{lf.digest(text)}", "source": "facebook", "url": url, "title": title,
                            "text": text, "posted_at": iso(2), "budget": None, "poster_link": True}, NOW)

    def poster_key(self, item):
        return [k for k in item["keys"] if k.startswith("poster:")]

    def test_the_same_post_copied_with_more_or_less_text_is_one_post(self):
        short = self.item(FIRST[:78] + "\u2026 See more")
        full = self.item(FIRST + " since the update on Monday. Budget 300 dollars.")
        self.assertNotEqual(short["id"], full["id"])
        self.assertEqual(len(self.poster_key(short)), 1)
        self.assertEqual(self.poster_key(short), self.poster_key(full))
        self.assertEqual(self.poster_key(full), ["poster:" + lf.digest(lf.canonical_url(POSTER) + "\n" + OPENING_12)])
        self.assertTrue(lf.is_seen(full, {k: "2026-12-03T18:00:00Z" for k in short["keys"]}))

    def test_posts_sharing_a_templated_opening_stay_separate(self):  # review finding 1
        one = self.item("We're hiring! Looking for a freelance developer to build a Shopify store for our brand")
        two = self.item("We're hiring! Looking for a freelance developer to build an n8n automation for our team")
        self.assertTrue(self.poster_key(one))
        self.assertNotEqual(self.poster_key(one), self.poster_key(two))
        self.assertFalse(lf.is_seen(two, {k: "2026-12-03T18:00:00Z" for k in one["keys"]}))

    def test_other_posters_and_other_posts_stay_separate(self):
        one = self.item(FIRST)
        self.assertNotEqual(self.poster_key(one), self.poster_key(self.item(FIRST, url="https://social.example/two")))
        self.assertNotEqual(self.poster_key(one), self.poster_key(self.item(
            "We are looking for a Shopify developer for our new store selling handmade soap and candles")))

    def test_short_posts_and_post_links_get_no_poster_key(self):
        self.assertEqual(self.poster_key(self.item("Who can build our bakery a website with online orders today")), [])
        linked = lf.annotate({"id": "facebook:1", "source": "facebook", "url": "https://social.example/posts/1",
                              "title": "t", "text": FIRST, "posted_at": iso(2), "budget": None}, NOW)
        self.assertEqual(self.poster_key(linked), [])

    def test_poster_keys_are_forgotten_soon_after_the_largest_window(self):  # review finding 1
        cand = self.item(FIRST)
        self.state.save_candidates({"candidates": [cand], "sources": {}})
        lf.cmd_mark_sent(self.cfg, self.state, [cand["id"]], NOW)
        self.assertTrue(self.poster_key(cand)[0] in self.state.seen())
        later = NOW + (self.cfg["windows_hours"][-1] + lf.POSTER_KEY_MARGIN_HOURS + 1) * 3600
        self.state.save_candidates({"candidates": [], "sources": {}})
        lf.cmd_mark_sent(self.cfg, self.state, [], later)
        seen = self.state.seen()
        self.assertNotIn(self.poster_key(cand)[0], seen)
        self.assertIn(cand["id"], seen)  # the post's own id is kept for the full retention

    def test_add_treats_a_recopied_poster_page_post_as_a_duplicate(self):
        self.collect()
        base = {"source": "facebook", "url": POSTER, "link": "poster", "title": "Virus on our website",
                "posted_at": iso(2)}
        first = {**base, "text": FIRST[:78] + "\u2026 See more"}
        again = {**base, "text": FIRST + " since the update on Monday."}
        out = lf.cmd_add(self.cfg, self.state, self.write("b.json", {"posts": [first, again], "searched": []}), NOW)
        self.assertEqual([r["result"] for r in out["results"]], ["added", "duplicate of a current candidate"])


class ShippedSettingsTests(unittest.TestCase):
    def test_min_leads_is_1_and_need_a_website_is_gone(self):  # R6
        self.assertEqual(SHIPPED["min_leads"], 1)
        self.assertNotIn('"need a website"', SHIPPED["browser"]["general_queries"])
        self.assertNotIn("need a website", PLAYBOOK.lower())
        self.assertEqual(lf.judging_rules(lf.load_config(HERE.parent / "config.json"))["max_comments"],
                         SHIPPED["reach"]["max_comments"])

    def test_config_checks_the_new_settings(self):  # R2, R3
        cases = [("reach", {"max_comments": -1}), ("reach", {"max_comments": 2.5}),
                 ("proof_by_niche", {"no-such-niche": "x"}), ("proof_by_niche", {"wordpress": 5}),
                 ("proof_by_niche", {"wordpress": "x" * 201}), ("proof_by_niche", [])]
        for key, value in cases:
            raw = json.loads(json.dumps(SHIPPED))
            raw[key] = value
            with tempfile_json(raw) as path, self.assertRaises(lf.InputError, msg=(key, value)):
                lf.load_config(path)

    def test_playbook_names_the_hard_rejections_and_asks_for_reach(self):  # R6
        for words in ("bait", "comment-farm", "personal", "in-person", "terms", "message_only", "comments",
                      "rules.max_comments", '"reach"'):
            self.assertIn(words, PLAYBOOK, words)
        self.assertNotIn("Do not reject a post for any\nother reason", PLAYBOOK)
        self.assertIn("asks me to sign in again", SCHEDULE)


class tempfile_json:
    def __init__(self, data):
        import tempfile
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "config.json"
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def __enter__(self):
        return self.path

    def __exit__(self, *exc):
        self.dir.cleanup()
        return False


if __name__ == "__main__":
    unittest.main()
