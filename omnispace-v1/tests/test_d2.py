"""An observed branch, a preference label and a policy comparison are distinct."""

import tempfile
import unittest
from pathlib import Path

from omni import d2, h07
from omni.replay import Replay


class Opportunity(unittest.TestCase):
    def test_all_conditions_verified_individually(self):
        self.assertEqual(d2.gate(d2.REQUIRED), "open")
        for key, value in d2.REQUIRED.items():
            for wrong in (None, int(value), not value, str(value)):
                self.assertEqual(d2.gate({**d2.REQUIRED, key: wrong}), key)
            self.assertEqual(d2.gate({k: v for k, v in d2.REQUIRED.items() if k != key}), key)

    def test_deterministic_h07_examples_cannot_establish_the_effect(self):
        now = h07.START + h07.REPLY + 60
        with tempfile.TemporaryDirectory() as folder:
            for case in h07.CASES:
                path = Path(folder) / (case + ".db")
                scope = h07.build(path, case)
                with Replay(path, scope.id, "replay", lambda: now) as r:
                    d1, row = r.episodes(now)
                    status, p = d2.review_decision(row)
                    self.assertNotEqual(d2.review_decision(d1)[0], "supported")
                    if case == "not_run":
                        self.assertEqual((status, p), ("not_run", None))
                    else:
                        self.assertEqual(status, "no_overlap")
                        self.assertEqual(p, int(row["choice"] == "remind"))

    def test_randomization_is_recorded_at_choice_before_delivery(self):
        row = dict(
            trigger="check",
            ran=True,
            choice="quiet",
            probability=0.35,
            options=dict(quiet="eligible", remind="eligible"),
        )
        self.assertEqual(d2.review_decision(row), ("supported", 0.65))
        row.update(choice="remind", probability=0.65)
        for branch in ("failed", "unanswered", "answered", "not_sent"):
            self.assertEqual(d2.review_decision(dict(row, branch=branch)), ("supported", 0.65))
        for bad in (None, 0, -1, True, float("nan"), float("inf"), "0.9"):
            self.assertEqual(
                d2.review_decision(dict(row, probability=bad)), ("unknown_probability", None)
            )
        self.assertEqual(d2.review_decision(dict(row, probability=0.03))[0], "weak_overlap")
        self.assertEqual(d2.review_decision(dict(row, probability=0.95))[0], "supported")
        row["options"]["remind"] = "uncertain"
        self.assertEqual(d2.review_decision(row)[0], "blocked")
        row["options"]["ask"] = "eligible"
        self.assertEqual(d2.review_decision(row)[0], "outside_trial")

    def test_silence_never_becomes_negative_feedback(self):
        for delivery in ("quiet", "failed", "not_sent"):
            self.assertIsNone(d2.label(delivery, "helpful", 1, 72))
        for rating in ("unknown", "withdrawn", None, "read"):
            self.assertIsNone(d2.label("read", rating, 1, 72))
        for delay in (-1, None, True, 12.3, 73):
            self.assertIsNone(d2.label("read", "helpful", delay, 96))
        self.assertEqual(d2.label("delivered", "helpful", 72, 72), 1)
        self.assertIsNone(d2.label("read", "bothered", 36, 35))
        self.assertEqual(d2.label("read", "bothered", 36, 36), -1)
