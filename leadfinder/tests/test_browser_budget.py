"""Budgets on posts read in the browser (live run 2026-11-30 19:38: a BDT monthly salary passed as "not stated").
Synthetic data only; no network."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_leadfinder import NOW, Base, iso

import leadfinder as lf

ZENTURA = {"type": "monthly", "min": 100000, "max": 120000, "currency": "BDT", "full_time": True}  # ~USD 6/h


def post(n, budget=None, **extra):
    p = {"source": "facebook", "url": f"https://www.facebook.com/p/{n}", "link": "post",
         "title": f"Need a website for shop {n}", "text": f"We need a WordPress website for shop {n}.",
         "posted_at": iso(2)}
    if budget is not None:
        p["budget"] = budget
    p.update(extra)
    return p


class BrowserBudgetTests(Base):
    def add(self, *posts):
        self.collect()
        return lf.cmd_add(self.cfg, self.state, self.write("browser.json", {"posts": list(posts), "searched": []}), NOW)

    def result(self, out, n):
        return next(r for r in out["results"] if r["url"].endswith(f"/p/{n}"))

    def candidate(self, n):
        return next(c for c in self.state.candidates()["candidates"] if c["url"].endswith(f"/p/{n}"))

    def test_full_time_monthly_salary_is_dropped_as_a_job(self):  # owner feedback 2026-12-01
        out = self.add(post(1, ZENTURA))
        self.assertEqual(self.result(out, 1)["result"], "dropped: full-time role")

    def test_each_period_is_converted_with_its_hours(self):
        hours = self.cfg["budget"]["hours_per_period"]
        floor = self.cfg["budget"]["floor_usd_per_hour"]
        for n, period in enumerate(("daily", "weekly", "monthly", "yearly"), 1):
            just_enough = floor * hours[period]
            out = self.add(post(10 * n, {"type": period, "max": just_enough, "currency": "USD", "hours_per_week": 40}),
                           post(10 * n + 1, {"type": period, "max": just_enough - 1, "currency": "USD",
                                             "hours_per_week": 40}))
            self.assertEqual(self.result(out, 10 * n)["result"], "added", period)
            self.assertEqual(self.result(out, 10 * n + 1)["result"], "dropped: pay below the hourly floor", period)

    def test_part_time_pay_per_period_is_not_checked_against_the_floor(self):
        # review finding 1: "$2,000 a month retainer" may be 10 hours a week; full-time hours would drop it
        out = self.add(post(1, {"type": "monthly", "max": 2000, "currency": "USD"}),
                       post(2, {"type": "monthly", "max": 2000, "currency": "USD", "full_time": False}))
        self.assertEqual(self.result(out, 1)["result"], "added")
        self.assertEqual(self.result(out, 2)["result"], "added")
        self.assertIsNone(self.candidate(1)["budget"]["hours"])

    def test_stated_hours_a_week_decide_the_hourly_rate(self):
        out = self.add(post(1, {"type": "monthly", "max": 2000, "currency": "USD", "hours_per_week": 10}),  # ~USD 50/h
                       post(2, {"type": "monthly", "max": 2000, "currency": "USD", "hours_per_week": 25}),  # USD 20/h
                       post(3, {"type": "weekly", "max": 600, "currency": "USD", "hours_per_week": 20}),
                       post(4, {"type": "daily", "max": 100, "currency": "USD", "hours_per_week": 10}))  # 2 h/day
        self.assertEqual(self.result(out, 1)["result"], "added")
        self.assertEqual(self.candidate(1)["budget"]["hours"], 40)
        self.assertEqual(self.result(out, 2)["result"], "dropped: pay below the hourly floor")
        self.assertEqual(self.result(out, 3)["result"], "added")
        self.assertEqual(self.result(out, 4)["result"], "added")
        self.assertEqual(self.candidate(4)["budget"]["hours"], 2)

    def test_full_time_is_dropped_whatever_the_hours_or_pay(self):  # owner feedback 2026-12-01: no full-time roles
        out = self.add(post(1, {"type": "monthly", "max": 120000, "currency": "BDT", "full_time": True,
                                "hours_per_week": 1}),
                       post(2, {"type": "monthly", "max": 2000, "currency": "USD", "full_time": True,
                                "hours_per_week": 10}),
                       post(3, {"type": "monthly", "max": 20000, "currency": "USD", "full_time": True}),
                       post(4, {"type": "yearly", "max": 250000, "currency": "USD", "full_time": True}))
        for n in (1, 2, 3, 4):
            self.assertEqual(self.result(out, n)["result"], "dropped: full-time role", n)

    def test_hours_longer_than_a_week_are_refused(self):
        out = self.add(post(1, {"type": "monthly", "max": 5000, "currency": "USD", "hours_per_week": 169}),
                       post(2, {"type": "monthly", "max": 5000, "currency": "USD", "hours_per_week": 168}))
        self.assertTrue(self.result(out, 1)["result"].startswith("added (budget ignored: hours_per_week"))
        self.assertEqual(self.result(out, 2)["result"], "dropped: pay below the hourly floor")  # USD 7/h

    def test_period_fields_never_spoil_hourly_or_fixed_pay(self):  # second review finding 2
        out = self.add(post(1, {"type": "fixed", "max": 300, "currency": "USD", "hours_per_week": "about 10"}),
                       post(2, {"type": "fixed", "max": 200, "currency": "USD", "hours_per_week": 1000}))
        self.assertEqual(self.result(out, 1)["result"], "added")
        self.assertIsNone(self.candidate(1)["budget"]["hours"])
        self.assertEqual(self.result(out, 2)["result"], "dropped: fixed budget below minimum")

    def test_amount_under_another_key_is_unreadable_not_none(self):  # third review finding 1
        misplaced = [{"type": "monthly", "amount": 120000, "currency": "BDT"},
                     {"type": "monthly", "salary": "100000-120000", "currency": "BDT"}]
        out = self.add(*[post(n, b) for n, b in enumerate(misplaced, 1)])
        for n, b in enumerate(misplaced, 1):
            self.assertEqual(self.result(out, n)["result"], "added (budget ignored: put the amount in min or max)", b)
            self.assertTrue(self.candidate(n)["budget_unreadable"], b)

    def test_values_naming_no_pay_are_no_budget(self):  # second review finding 3
        none = [{}, "", "not stated", "DM for rate", {"type": "monthly", "currency": "USD"}, [], False, 0,
                {"type": "monthly", "currency": "USD", "hours_per_week": 40, "min": None}]
        out = self.add(*[post(n, b) for n, b in enumerate(none, 1)])
        for n, b in enumerate(none, 1):
            self.assertEqual(self.result(out, n)["result"], "added", b)
            self.assertIsNone(self.candidate(n)["budget"], b)
            self.assertNotIn("budget_unreadable", self.candidate(n), b)

    def test_type_is_read_without_case(self):
        out = self.add(post(1, {"type": " Monthly", "max": 120000, "currency": "BDT", "hours_per_week": 40}))
        self.assertEqual(self.result(out, 1)["result"], "dropped: pay below the hourly floor")

    def test_hourly_and_fixed_use_the_existing_limits(self):
        out = self.add(post(1, {"type": "hourly", "max": 24, "currency": "USD"}),
                       post(2, {"type": "hourly", "max": 25, "currency": "USD"}),
                       post(3, {"type": "fixed", "max": 249, "currency": "USD"}),
                       post(4, {"type": "fixed", "min": 250, "currency": "USD"}))
        self.assertEqual(self.result(out, 1)["result"], "dropped: hourly budget below floor")
        self.assertEqual(self.result(out, 2)["result"], "added")
        self.assertEqual(self.result(out, 3)["result"], "dropped: fixed budget below minimum")
        self.assertEqual(self.result(out, 4)["result"], "added")

    def test_the_top_of_a_range_decides(self):
        out = self.add(post(1, {"type": "hourly", "min": 10, "max": 30, "currency": "USD"}))
        self.assertEqual(self.result(out, 1)["result"], "added")

    def test_currency_is_converted_and_case_does_not_matter(self):
        out = self.add(post(1, {"type": "hourly", "max": 25, "currency": "eur"}),
                       post(2, {"type": "hourly", "max": 2000, "currency": "INR"}))
        self.assertEqual(self.result(out, 1)["result"], "added")
        self.assertEqual(self.candidate(1)["budget"]["currency"], "EUR")
        self.assertEqual(self.result(out, 2)["result"], "dropped: hourly budget below floor")  # about USD 24

    def test_unknown_currency_is_kept_and_shown(self):
        out = self.add(post(1, {"type": "monthly", "max": 5, "currency": "XYZ"}))
        self.assertEqual(self.result(out, 1)["result"], "added")
        self.assertIsNone(self.candidate(1)["budget"]["max_usd"])
        self.assertEqual(lf._budget(self.candidate(1)["budget"]), "XYZ 5 per month")

    def test_invalid_budgets_are_ignored_not_the_post(self):
        bad = [{"type": "per project", "max": 500, "currency": "USD"},
               {"type": "fixed", "max": -5, "currency": "USD"},
               {"type": "fixed", "max": True, "currency": "USD"},
               {"type": "fixed", "max": "500", "currency": "USD"},
               {"type": "fixed", "min": 900, "max": 500, "currency": "USD"},
               {"type": "fixed", "max": float("inf"), "currency": "USD"},
               {"type": "fixed", "max": 500, "currency": "dollars"},
               {"type": "fixed", "max": 500},
               {"type": ["monthly"], "max": 500, "currency": "USD"},  # review finding 2: crashed add
               {"type": {"m": 1}, "max": 500, "currency": "USD"},
               {"type": "fixed", "max": 10 ** 400, "currency": "USD"},  # review finding 3: OverflowError
               {"type": "fixed", "max": 1e13, "currency": "USD"},
               {"type": "fixed", "max": 0, "currency": "USD"},  # review finding 10: "negotiable" written as 0
               {"type": "fixed", "min": 0, "currency": "USD"},
               {"type": "fixed", "max": 500, "currency": "USD\n"},  # review finding 11
               {"type": "monthly", "max": 500, "currency": "USD", "hours_per_week": 0},
               {"type": "monthly", "max": 500, "currency": "USD", "hours_per_week": "40"},
               {"type": "monthly", "max": 500, "currency": "USD", "full_time": "maybe"},
               "USD 500 a month",
               "USD 500",
               [500]]
        out = self.add(*[post(n, b) for n, b in enumerate(bad, 1)])
        for n, b in enumerate(bad, 1):
            self.assertTrue(self.result(out, n)["result"].startswith("added (budget ignored: "), (b, self.result(out, n)))
            self.assertIsNone(self.candidate(n)["budget"], b)
            self.assertTrue(self.candidate(n)["budget_unreadable"], b)

    def test_unreadable_budget_is_never_reported_as_not_stated(self):  # review finding 5
        self.add(post(1, {"type": "per project", "max": 500, "currency": "USD"}))
        cand = self.candidate(1)
        judged = self.write("judged.json", [{"id": cand["id"], "title": cand["title"], "score": 8, "reason": "fits"}])
        report = lf.cmd_select(self.cfg, self.state, judged)["report"]
        self.assertIn("Budget: stated in the post (see the link)", report)
        self.assertNotIn("not stated", report)

    def test_null_budget_is_the_same_as_none(self):
        explicit_null = post(2)
        explicit_null["budget"] = None
        out = self.add(post(1), explicit_null)
        self.assertEqual(self.result(out, 1)["result"], "added")
        self.assertEqual(self.result(out, 2)["result"], "added")

    def test_report_shows_the_stated_pay(self):
        self.assertEqual(lf._budget({"type": "monthly", "min": 100000, "max": 120000, "currency": "BDT"}),
                         "BDT 100000-120000 per month")
        self.assertEqual(lf._budget({"type": "yearly", "min": 1200000, "max": 1440000, "currency": "BDT"}),
                         "BDT 1200000-1440000 per year")  # review finding 4: was 1.2e+06
        self.assertEqual(lf._budget({"type": "yearly", "max": 1200000.0, "currency": "BDT"}),
                         "BDT 1200000 per year")  # JSON may give a whole number as a float
        self.assertEqual(lf._budget({"type": "hourly", "max": 27.5, "currency": "USD"}), "USD 27.5 per hour")
        self.assertEqual(lf._budget({"type": "hourly", "max": 27.25, "currency": "USD"}), "USD 27.25 per hour")
        self.assertEqual(lf._budget({"type": "fixed", "max": 10 ** 400, "currency": "XYZ"}),
                         "XYZ " + "1" + "0" * 19 + " fixed")  # second review finding 6: OverflowError before
        for period, unit in (("daily", "per day"), ("weekly", "per week"), ("yearly", "per year"),
                             ("hourly", "per hour"), ("fixed", "fixed")):
            self.assertEqual(lf._budget({"type": period, "max": 50, "currency": "USD"}), f"USD 50 {unit}")

    def test_selected_browser_lead_reports_its_budget(self):
        self.add(post(1, {"type": "fixed", "min": 800, "max": 1200, "currency": "USD"}))
        cand = self.candidate(1)
        judged = self.write("judged.json", [{"id": cand["id"], "title": cand["title"], "score": 8, "reason": "fits"}])
        out = lf.cmd_select(self.cfg, self.state, judged)
        self.assertIn("Budget: USD 800-1200 fixed", out["report"])


    def test_freelancer_budgets_now_show_their_type(self):  # review finding 8: deliberate report change
        self.assertEqual(lf._budget({"type": "fixed", "min": 100, "max": 250, "currency": "USD", "max_usd": 250}),
                         "USD 100-250 fixed")
        self.assertEqual(lf._budget({"type": None, "min": 30, "max": 30, "currency": "USD"}), "USD 30")

    def test_rules_carry_the_rates_and_hours(self):  # review finding 12: the playbook points at these
        rules = lf.judging_rules(self.cfg)
        self.assertEqual(rules["fx_to_usd"]["BDT"], self.cfg["budget"]["fx_to_usd"]["BDT"])
        self.assertNotIn("_as_of", rules["fx_to_usd"])
        self.assertEqual(rules["hours_per_period"]["monthly"], self.cfg["budget"]["hours_per_period"]["monthly"])


class HoursConfigTests(Base):
    def raw(self):
        return json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))

    def test_shipped_hours_cover_every_period(self):
        self.assertEqual(set(self.cfg["budget"]["hours_per_period"]) - {"_comment"},
                         {"daily", "weekly", "monthly", "yearly"})

    def test_rejects_missing_or_bad_hours(self):
        for bad in (None, {"daily": 8, "weekly": 40, "monthly": 160}, {"daily": 0, "weekly": 40, "monthly": 160,
                    "yearly": 1920}, {"daily": True, "weekly": 40, "monthly": 160, "yearly": 1920},
                    {"daily": "8", "weekly": 40, "monthly": 160, "yearly": 1920}):
            raw = self.raw()
            if bad is None:
                del raw["budget"]["hours_per_period"]
            else:
                raw["budget"]["hours_per_period"] = bad
            with self.assertRaises(lf.InputError, msg=bad):
                lf.load_config(self.write("bad.json", raw))


class PlaybookTests(unittest.TestCase):
    def test_playbook_asks_for_the_budget_and_keeps_short_requests(self):
        text = (HERE.parent / "PLAYBOOK.md").read_text(encoding="utf-8")
        self.assertIn('"budget"', text)
        for period in ("hourly", "fixed", "daily", "weekly", "monthly", "yearly"):
            self.assertIn(f"`{period}`", text)
        self.assertIn("full-time", text.lower())
        self.assertIn("deadline", text)
        self.assertIn('"full_time": true', text)
        self.assertIn("`hours_per_week`", text)
        self.assertNotIn('"hours":', text)
        self.assertIn("rules.fx_to_usd", text)
        self.assertNotIn("clearly below", text)  # review finding 6: the code drops anything below the floor
        example = text[text.index("```json"):text.index("```", text.index("```json") + 7)]
        self.assertIn('"budget"', example)  # review finding 9


if __name__ == "__main__":
    unittest.main()
