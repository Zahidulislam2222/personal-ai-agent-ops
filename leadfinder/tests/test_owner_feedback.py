"""The owner's feedback on delivered leads (1 December 2026): no full-time roles, nothing outside the owner's
stack, no staffing contracts, no filled roles, no posts older than 14 days; Shopify stays in the stack.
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
from test_leadfinder import NOW, Base, iso

import leadfinder as lf

HOUR = 3600


class FeedbackTests(Base):
    def item(self, title, text="", hours=1.0, budget=None):
        return {"id": "s:1", "source": "s", "url": "https://x.example/p/1", "title": title, "text": text,
                "posted_at": iso(hours), "budget": budget}

    def drop(self, title, text="", **kw):
        return lf.drop_reason(self.cfg, self.item(title, text, **kw), NOW)

    def signals(self, title, text=""):
        return lf.add_signals(self.cfg, self.item(title, text))

    def test_full_time_titles_are_dropped(self):
        for title in ["[HIRING] Full-Time Close CRM & n8n Automation Engineer | Remote | $2,000-$3,000 USD/Month",
                      "Full time WordPress developer (monthly salary)", "Fulltime Shopify developer needed",
                      "Steward is hiring a WordPress developer, full-time"]:
            self.assertEqual(self.drop(title), "full-time role", title)

    def test_part_time_and_full_stack_titles_are_kept(self):
        for title in ["Part-time or full-time n8n help", "Full-stack developer for a booking web app",
                      "Need a Shopify store built", "Long-term WordPress maintenance contract",
                      "Not full-time: small Shopify fix", "Freelance (not full time) WP help",
                      "Full time-zone overlap required for n8n work", "Contract or full-time React developer",
                      "Full-time/contract Next.js engineer"]:
            self.assertIsNone(self.drop(title), title)

    def test_full_time_in_the_text_is_a_signal_not_a_drop(self):
        item = self.signals("n8n workflow for our clinic", "This is not a full-time role, about 10 hours a week.")
        self.assertIsNone(self.drop(item["title"], item["text"]))
        self.assertTrue(item["mentions_full_time"])
        self.assertFalse(self.signals("n8n workflow for our clinic", "A two-week build.")["mentions_full_time"])

    def test_titles_marked_filled_or_closed_are_dropped(self):
        for title in ["[Filled] Need an n8n developer", "(CLOSED) Shopify theme fix", "Filled: WordPress site speed",
                      "Bubble developer needed - FILLED", "Need a React dev | hired", "Position filled: Make expert",
                      "Webflow help — closed.", "Role closed - n8n builder"]:
            self.assertEqual(self.drop(title), "marked filled or closed", title)

    def test_titles_using_filled_or_closed_as_ordinary_words_are_kept(self):
        for title in ["Closed-loop CRM automation with n8n", "Template pre-filled from our CRM",
                      "Fix my form that never gets filled", "Need help with auto-filled PDF forms",
                      "Closed beta app needs a backend developer", "Job closed out integration",
                      "Role is closed source", "Position is closed-loop", "Zapier: notify Slack when job closed in Jobber"]:
            self.assertIsNone(self.drop(title), title)

    def test_outside_stack_staffing_and_filled_are_signals(self):
        cases = {
            "outside_stack": ["Bubble developer for our MVP", "Redpoint and IBM DB2 healthcare data pipelines",
                              "Migrate from bubble.io to Next.js", "DB2 reporting work", "Our app is built on Bubble"],
            "staffing_contract": ["W2 contract, US only", "C2C or corp-to-corp welcome", "Contract-to-hire role",
                                  "Our client is seeking a WordPress developer", "Posted on behalf of our client",
                                  "I'm a recruiter with a 12-month role", "This is a contract on W2"],
            "marked_filled": ["Update: the position has been filled, thanks all", "Already hired, thanks",
                              "We are no longer accepting applications", "Already found a developer"],
        }
        for signal, texts in cases.items():
            for text in texts:
                item = self.signals("Developer needed", text)
                self.assertTrue(item[signal], (signal, text))
                self.assertIsNone(self.drop("Developer needed", text), text)  # signals never drop
        clean = self.signals("Need a Shopify store and an n8n order workflow", "Budget USD 1,500, two weeks.")
        for signal in ("outside_stack", "staffing_contract", "marked_filled", "mentions_full_time"):
            self.assertFalse(clean[signal], signal)

    def test_ordinary_words_do_not_raise_the_new_signals(self):
        for title, text, signal in [
                ("Need a recruiting website for our school", "A careers page and an n8n form flow.", "staffing_contract"),
                ("Recruiters dashboard app", "A React dashboard for our recruiters.", "staffing_contract"),
                ("Recruitment agency website on WordPress", "We are a recruitment agency; we need a new site.",
                 "staffing_contract"),
                ("W-2 forms for our payroll app", "Generate W-2 forms as PDFs.", "staffing_contract"),
                ("Speech bubble UI for our chat widget", "Also a bubble chart on the dashboard.", "outside_stack"),
                ("Rescue our WordPress site", "We hired someone last year who left the code broken.",
                 "marked_filled")]:
            self.assertFalse(self.signals(title, text)[signal], title)

    def test_warning_signals_fill_slots_last(self):
        def cand(n, **signals):
            return {"id": f"s:{n}", "source": "s", "age_hours": 1.0, "service_match": True, **signals}
        items = [cand(1, outside_stack=True), cand(2, staffing_contract=True), cand(3, marked_filled=True),
                 cand(4, mentions_full_time=True), cand(5)]
        self.assertEqual(lf.fair_share(items, 10, 10, None, self.cfg["windows_hours"])[0]["id"], "s:5")
        for signal in ("outside_stack", "staffing_contract", "marked_filled", "mentions_full_time"):
            self.assertIn(signal, lf.WARNING_SIGNALS)
        self.assertNotIn("service_match", lf.WARNING_SIGNALS)

    def test_browser_full_time_pay_is_dropped_part_time_is_kept(self):
        self.collect()
        posts = [post(1, {"type": "monthly", "max": 9000, "currency": "USD", "full_time": True}),
                 post(2, {"type": "monthly", "max": 2000, "currency": "USD", "hours_per_week": 10}),
                 post(3, {"type": "hourly", "max": 60, "currency": "USD", "full_time": True}),  # a full-time job too
                 post(4, {"type": "monthly", "max": 9000, "currency": "USD", "full_time": "true"}),
                 post(5, {"type": "monthly", "max": 9000, "currency": "XX", "full_time": 1}),  # unusable otherwise
                 post(6, {"type": "monthly", "max": 9000, "currency": "USD", "full_time": "Yes",
                          "hours_per_week": 500}),
                 post(7, {"type": "monthly", "max": 2000, "currency": "USD", "full_time": False,
                          "hours_per_week": 10}),
                 post(8, {"type": "monthly", "max": 2000, "currency": "USD", "full_time": "no",
                          "hours_per_week": 10})]
        out = lf.cmd_add(self.cfg, self.state, self.write("b.json", {"posts": posts, "searched": []}), NOW)
        results = {r["url"].rsplit("/", 1)[1]: r["result"] for r in out["results"]}
        for n in "13456":
            self.assertEqual(results[n], "dropped: full-time role", n)
        self.assertEqual(results["2"], "added")
        self.assertEqual(results["7"], "added")
        self.assertTrue(results["8"].startswith("added (budget ignored"))  # "no" is not a valid flag, nor full-time

    def test_oldest_window_is_14_days(self):
        self.assertEqual(self.cfg["windows_hours"][-1], 14 * 24)
        self.assertEqual(self.drop("Need an n8n workflow", hours=14 * 24 + 1), "older than the largest window")
        self.assertIsNone(self.drop("Need an n8n workflow", hours=14 * 24 - 1))

    def test_bubble_is_out_shopify_stays(self):
        raw = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
        forums = [f["url"] for f in raw["sources"]["discourse"]["forums"]]
        self.assertFalse([u for u in forums if "bubble" in u])
        self.assertTrue([u for u in forums if "n8n" in u] and [u for u in forums if "make.com" in u])
        self.assertNotIn("bubble", raw["keywords"]["service"])
        self.assertIn("shopify", raw["keywords"]["service"])
        self.assertTrue(any(n["key"] == "shopify" for n in raw["niches"]))
        self.assertFalse(self.signals("Need a Shopify developer for my store")["outside_stack"])

    def test_playbook_carries_the_owner_rules(self):
        playbook = (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8")
        for words in ["staffing-agency contract", "outside the owner's stack", "Shopify, WordPress and every other",
                      "full-time role paid a monthly salary", "`\"full_time\": true`", "applications are"]:
            self.assertIn(words, playbook)
        self.assertNotIn("Webflow, Bubble", playbook)


if __name__ == "__main__":
    unittest.main()
