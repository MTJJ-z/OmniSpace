"""End-to-end archive checks require only the standard library."""

import hashlib
import json
import math
import unittest
from pathlib import Path
from unittest.mock import patch

from omni import budget_archive as budget
from omni.d2_policy import ARMS


class BudgetArchive(unittest.TestCase):
    def test_manifest_and_clocks(self):
        raw = (budget.ROOT / "index.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), budget.MANIFEST)
        self.assertEqual(len(json.loads(raw)["files"]), 15)
        for group in budget.GROUPS:
            report = budget.route([group])
            self.assertTrue(report["synthetic"])
            self.assertEqual(report["group"], group)
            self.assertEqual(report["passed"], 4 * report["people"])
            self.assertEqual(report["homes"] * 2, report["people"])
            self.assertEqual(set(report["views"]), set(budget.MODES))
            for name in ARMS:
                windows = {k: v["arms"][name] for k, v in report["views"].items()}
                complete = windows["eligible"]
                self.assertEqual(complete["planned"], report["people"])
                self.assertEqual(
                    windows["by_four"]["planned"] + complete["elapsed"]["after_four"], report["people"]
                )
                for row in windows.values():
                    self.assertEqual(row["planned"], row["simulation"]["attempts"])
                    self.assertEqual(
                        row["ratings"]["rated"] + row["ratings"]["unknown"], row["delivered"]
                    )
                    if group == "null":
                        self.assertEqual(row["simulation"]["truth"]["mean"], 0)

    def test_resampling_counts_and_signs(self):
        for group in budget.GROUPS:
            obj = budget.route([group, "repeat"])
            info, trace = obj["info"], obj["trace"]
            self.assertEqual(len(trace), info["draws"])
            self.assertEqual(len(trace), sum(info["histogram"]["counts"]))
            self.assertEqual(info["both_positive"]["count"], sum(m > max(h, s) for m, h, s in trace))
            self.assertEqual(info["household_positive"]["count"], sum(m > h for m, h, s in trace))
            self.assertEqual(info["seed_positive"]["count"], sum(m > s for m, h, s in trace))
            self.assertTrue(all(math.isfinite(n) for row in trace for n in row))
            self.assertAlmostEqual(sum(row[0] for row in trace) / len(trace), info["empirical_mean"])
        self.assertEqual(info["truth"]["mean"], 0)

    def test_calendar_stops_while_eligible_waits(self):
        preview = ["new", "step", "linear", "5"]
        closed = budget.route(preview + ["4"])
        self.assertEqual(closed["steps"][-1]["gate"], "occupied")
        self.assertTrue(all(v is None for v in closed["attempts"].values()))
        self.assertFalse(closed["finished"])
        after = budget.route(preview + ["5"])
        self.assertEqual(after["attempts"], dict(eligible=5, calendar=None, by_four=None))
        self.assertEqual(after["steps"][-1]["decisions"]["calendar"]["reason"], "ended")
        self.assertEqual(budget.route(preview + ["4"]), closed)
        self.assertEqual(after["commands"] + after["sent"], 0)

    def test_sampled_streams_have_no_logged_outcomes_or_hidden_features(self):
        for group in budget.GROUPS:
            cases = budget._archive(group + "-cases")
            self.assertEqual(len(cases), budget.EXAMPLES)
            for case in cases:
                self.assertEqual(set(case), {"model", "uniform", "steps"})
                self.assertEqual(sum(e["gate"] == "open" for e in case["steps"]), 4)
                for e in case["steps"]:
                    self.assertEqual(set(e), {"gate", "values"} if e["gate"] == "open" else {"gate"})
                final = budget.play(case, "agent", len(case["steps"]))
                self.assertTrue(final["finished"])
                self.assertTrue(0 < final["attempts"]["eligible"] <= len(case["steps"]))
                for mode in budget.MODES:
                    self.assertLessEqual(sum(e["decisions"][mode]["pick"] for e in final["steps"]), 1)

    def test_private_and_no_lookahead(self):
        case = budget._archive("new-cases")[0]
        first = case["steps"][0]
        for code in ("known_member", "trial_consent", "same_binding"):
            raw = case | {"steps": [first, {"gate": code}, first, first, first]}
            cut = budget.play(raw, "first", 2)
            self.assertEqual(cut, budget.play(raw | {"steps": raw["steps"][:2]}, "first", 2))
            self.assertTrue(cut["private"])
            self.assertIsNone(cut["attempts"])
            self.assertTrue(all(not ({"signals", "decisions"} & e.keys()) for e in cut["steps"]))
            later = budget.play(raw, "first", 3)
            self.assertEqual(later["attempts"]["eligible"], 1)
            self.assertNotIn("signals", later["steps"][0])
            self.assertIn("signals", later["steps"][-1])

    def test_missing_weight_never_creates_a_selection(self):
        case = budget._archive("new-cases")[0]
        with patch("omni.d2_archive._archive", side_effect=ValueError):
            current = budget.play(case, "linear", len(case["steps"]))
            self.assertTrue(current["degraded"])
            self.assertEqual(current["steps"][-1]["decisions"]["eligible"]["reason"], "no_model")
            self.assertFalse(any(current["attempts"].values()))
            self.assertEqual(budget.play(case, "first", 1)["attempts"]["calendar"], 1)

    def test_only_published_views_are_open(self):
        for path in (
            [],
            ["stream"],
            ["new", "secret"],
            ["later", "cases"],
            ["new", "step", "bad", "1", "2"],
            ["new", "step", "linear", "0", "1"],
            ["new", "step", "linear", "1", "2.0"],
            ["new", "step", "agent", "2", "⑦"],
            ["new", "step", "linear", "1", "8"],
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                budget.route(path)
        with self.assertRaises(ValueError):
            budget._checked(Path(__file__), "invalid")
