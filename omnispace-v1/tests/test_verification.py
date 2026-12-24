"""Scoring and review are downstream of the predictor. They never amend the saved cut."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from omni import verification, watching, week
from omni.series import FUTURE, TYPICAL
from omni.store import Store


class Verification(unittest.TestCase):
    def setUp(self):
        self.s = watching.new_state()

    def do(self, action, **data):
        watching.act(self.s, action, data)

    def go(self, t, day=None):
        self.do("seek", day=self.s["day"] if day is None else day, offset=t)

    def save(self, t=0, day=0):
        self.go(t, day)
        self.do("bookmark")

    def checks(self, t, day=None, index=-1):
        self.go(t, day)
        return verification.review(self.s)[index]["checks"]

    def test_at_cut_only_typical_and_no_generated_hypothetical_labels(self):
        self.do("request")
        self.do("bookmark")
        item = verification.review(self.s)[0]
        self.assertEqual(set(item["forecast"]["future"]), {"quiet", "remind", "heat_only"})
        checks = item["checks"]
        self.assertEqual(set(checks), set(TYPICAL + FUTURE))
        self.assertIs(checks["typical"]["actual"], True)
        self.assertEqual([k for k, v in checks.items() if "actual" in v], ["typical"])
        self.assertEqual(checks["self30m"]["status"], "pending")
        self.assertNotIn("error", checks["on10s"])
        self.assertNotIn("value", checks)

    def test_horizons_read_only_at_or_before_cursor_even_if_story_is_modified(self):
        self.save()
        initial = deepcopy(self.s["cuts"])
        seen = []
        snapshot = week.snapshot

        def audited(s, i, t):
            seen.append(t)
            self.assertEqual(i, 0)
            self.assertLessEqual(t, s["now"])
            return snapshot(s, i, t)

        with patch("omni.week.snapshot", audited):
            for t, expected in [
                (0, 1),
                (9, 1),
                (10, 2),
                (299, 2),
                (300, 4),
                (1799, 4),
                (1800, 6),
                (7199, 6),
                (7200, 9),
                (0, 1),
            ]:
                row = self.checks(t)
                self.assertEqual(sum("actual" in v for v in row.values()), expected)
            self.assertIn(300, seen)
        self.assertEqual(initial, self.s["cuts"])
        self.assertEqual(self.checks(1800)["self30m"]["source"], "self")
        self.assertTrue(self.checks(1800)["self30m"]["actual"])

    def test_confirmed_late_negative_requires_a_real_actor(self):
        self.save(day=1)
        self.assertEqual(self.checks(1800)["self30m"]["status"], "await_actor")
        self.assertNotIn("actual", self.checks(2999)["self30m"])
        self.assertFalse(self.checks(3000)["self30m"]["actual"])
        self.assertEqual(self.checks(3000)["self_minutes"]["actual"], 50)
        self.save(day=6)
        sunday = self.checks(7200)
        for k in ("self30m", "self_minutes", "on2h", "duration2h", "reopen2h"):
            self.assertEqual(sunday[k]["status"], "untimed")
            self.assertNotIn("actual", sunday[k])
        self.assertNotIn("untimed", str(self.checks(7199)))
        self.save(day=9)
        self.assertEqual(self.checks(7200)["self30m"]["status"], "unconfirmed")

    def test_asks_and_friday_delivery_are_interventions_but_not_shadow_suggestions(self):
        self.save(day=4)
        self.assertEqual(self.checks(29)["bath5m"]["status"], "pending")
        for t in (30, 60, 90, 7200):
            checks = self.checks(t)
            self.assertTrue(checks["on10s"]["actual"])
            for name in ("play5m", "self30m", "self_minutes", "on2h"):
                self.assertEqual(checks[name]["status"], "intervention")
                self.assertEqual(checks[name]["offset"], 30)
                self.assertEqual(checks[name]["source"], "remind")
        self.save(day=week.ASK_DAY)
        self.do("ask")
        self.assertEqual(self.checks(0)["on10s"]["status"], "intervention")
        self.assertEqual(self.checks(0)["on10s"]["source"], "ask")
        self.go(0, week.REPLY_DAY)
        self.do("answer", id="Q1", value="remind10", save=True)
        self.save(day=week.CHECK_DAY)
        self.assertTrue(self.checks(7200)["play5m"]["actual"])
        self.assertEqual(len(watching.view(self.s)["recommendations"]), 1)
        self.assertIn("actual", self.checks(7200)["on2h"])

    def test_dont_silently_extend_a_partial_record_into_the_next_day(self):
        self.save(t=5)
        for day, t in [(0, 7200), (1, 90), (10, 600)]:
            row = self.checks(t, day)
            self.assertEqual(row["on2h"]["status"], "short")
            self.assertEqual(row["duration2h"]["status"], "short")
            self.assertAlmostEqual(row["self_minutes"]["actual"], (1800 - 5) / 60)

    def test_reopening_counts_both_intervals_and_the_timer_is_not_a_member(self):
        self.save(day=week.CONTROL_DAY)
        row = self.checks(7200)
        self.assertEqual(row["duration2h"]["actual"], 50)
        self.assertIs(row["on2h"]["actual"], False)
        self.assertIs(row["reopen2h"]["actual"], True)
        self.assertEqual(row["self_minutes"]["actual"], 30)
        self.save(2400, week.CONTROL_DAY)
        again = self.checks(3600)
        self.assertIs(again["self30m"]["actual"], False)
        self.assertEqual(again["self30m"]["source"], "timer")
        self.assertEqual(again["self_minutes"]["status"], "timer")
        self.assertNotIn("actual", again["self_minutes"])

    def test_later_forks_only_close_windows_still_open(self):
        self.save()
        self.go(1799)
        self.do("edit", water="on")
        earlier = self.checks(7200, index=0)
        self.assertTrue(earlier["play5m"]["actual"])
        self.assertEqual(earlier["self30m"]["status"], "fork")
        self.assertNotIn("actual", earlier["self30m"])
        self.do("restore")
        self.assertTrue(self.checks(1800, index=0)["self30m"]["actual"])
        self.go(1801)
        self.do("edit", heating="on")
        later = self.checks(7200, index=0)
        self.assertTrue(later["self30m"]["actual"])
        self.assertEqual(later["on2h"]["status"], "fork")

    def test_same_second_and_earlier_edits_invalidate_the_original_inputs(self):
        self.save(t=60)
        self.do("edit", heating="conflict")
        self.do("bookmark")
        rows = verification.review(self.s)
        self.assertEqual(rows[0]["checks"]["typical"]["status"], "changed")
        self.assertEqual(rows[1]["checks"]["typical"]["status"], "invalid")
        self.do("restore")
        rows = verification.review(self.s)
        self.assertEqual(rows[0]["checks"]["typical"]["status"], "verified")
        self.assertEqual(rows[1]["checks"]["typical"]["status"], "changed")
        self.save(day=2)
        self.go(0, 0)
        self.do("edit", playing="off")
        self.assertEqual(self.checks(0, 2)["typical"]["status"], "changed")

    def test_version_and_member_scope_excludes_other_records_and_labels(self):
        self.save()
        self.do("focus", member="V")
        self.assertEqual(verification.review(self.s), [])
        self.do("bookmark")
        self.assertEqual(self.checks(1800)["self30m"]["status"], "actor")
        self.do("replace")
        self.assertEqual(verification.review(self.s), [])
        self.do("focus", member="U")
        self.assertEqual(verification.review(self.s), [])
        self.assertTrue(self.checks(10)["on10s"]["actual"])
        self.do("forget")
        self.assertEqual(verification.review(self.s), [])
        self.do("focus", member="V")
        self.assertEqual(len(verification.review(self.s)), 1)

    def test_no_recomputation_when_selection_changes_or_models_fail(self):
        self.save()
        original = deepcopy(self.s["cuts"][0])
        self.do("options", model="mean", fail=True)
        self.do("bookmark")
        self.go(7200)
        with patch("omni.predict.infer", side_effect=AssertionError("rescored the past")):
            rows = verification.review(self.s)
        self.assertEqual(rows[0]["forecast"], original["forecast"])
        self.assertEqual({v["status"] for v in rows[1]["checks"].values()}, {"no_prediction"})
        self.assertEqual(len(verification.aggregate(rows)), 1)
        self.s["cuts"][0].pop("_path")
        self.assertEqual(self.checks(7200, index=0)["typical"]["status"], "legacy")
        self.assertEqual(verification.aggregate(verification.review(self.s)), [])

    def test_scores_are_in_correct_units_and_are_deduped_per_state_model(self):
        self.save()
        self.do("options", head="none")
        self.do("bookmark")
        self.save(day=1)
        self.go(7200)
        rows = verification.review(self.s)
        self.assertEqual(len(rows), 3)
        metrics = verification.aggregate(rows)[0]["metrics"]
        for key in ("on10s", "self30m", "duration2h", "self_minutes"):
            expected = []
            for i in (0, 2):
                p = rows[i]["forecast"]["future"]["quiet"][key]
                if key in ("self_minutes", "duration2h"):
                    expected.append(abs(120 * p - (30 if i == 0 else 50)))
                else:
                    expected.append((p - int(i == 0 or key == "on10s")) ** 2)
            self.assertEqual(metrics[key]["n"], 2)
            self.assertAlmostEqual(metrics[key]["mean"], sum(expected) / 2)
        self.go(0, 1)
        self.do("options", mask="related")
        self.do("bookmark")
        self.do("options", model="object_gate", edges=[1])
        self.do("bookmark")
        groups = verification.aggregate(verification.review(self.s))
        self.assertEqual(len(groups), 3)

    def test_sqlite_keeps_estimates_and_rebuilds_visibility_after_restart(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            store = Store(path)
            key = store.create()
            first = store.perform(key, "replay", 0, "bookmark", {})
            before = json.loads(json.dumps(first["saved"]))
            self.assertEqual(first["checks"][0]["self30m"]["status"], "pending")
            advanced = store.perform(key, "replay", 1, "seek", {"day": 0, "offset": 7200})
            self.assertTrue(advanced["checks"][0]["self30m"]["actual"])
            restarted = Store(path)
            self.assertEqual(restarted.read(key, "replay")["scores"], advanced["scores"])
            rewound = restarted.perform(key, "replay", 2, "seek", {"day": 0, "offset": 0})
            self.assertEqual(advanced["saved"], before)
            self.assertEqual(rewound["saved"], before)
            self.assertEqual(rewound["checks"], first["checks"])
            self.assertNotIn("checks", restarted.export(key)["state"]["replay"]["cuts"][0])
