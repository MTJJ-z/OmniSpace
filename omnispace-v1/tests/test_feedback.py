"""Reproduce the isolated feedback claims, including failures and data fences."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from tools import verify_feedback, verify_pairs
from tools.bed_trial import gate as g

DATA = Path(__file__).resolve().parents[1] / "data"


class FeedbackTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = (DATA / "feedback.json").read_bytes()
        cls.record = json.loads(cls.raw)
        cls.index = {x["name"]: i for i, x in enumerate(cls.record["cases"])}

    def reject(self, case, path, value):
        record = deepcopy(self.record)
        row = record if not case else record["cases"][self.index[case]]
        for key in path[:-1]:
            row = row[key]
        row[path[-1]] = value
        with self.subTest(case=case, path=path), self.assertRaises(AssertionError):
            verify_feedback.verify(json.dumps(record).encode())

    def test_count_and_no_further_access(self):
        summary = verify_feedback.verify(self.raw)
        self.assertEqual(summary["additional"], 0)
        self.assertEqual(summary["commands"], 28)
        self.assertEqual(summary["notices"], 4)
        self.assertEqual(summary["outcomes"]["done"], 12)
        self.assertEqual(summary["stopped_early"], 12)
        self.assertEqual(summary["closed_to_repeat"], 28)
        self.assertEqual(summary["closed_by_timer"], 4)

    def test_boundaries(self):
        self.reject(None, ["sources", "trace.py"], "0" * 64)
        self.reject(None, ["real_devices"], False)
        self.reject(None, ["seconds"], 40)
        self.reject("valid", ["reader"], "ok")
        self.reject("valid", ["snapshot", "occupied", "value"], 0)
        self.reject("valid", ["snapshot", "permission", "member"], "V")
        self.reject("valid", ["snapshot", "temperature", "evidence", 0, "available_at"], 1.0)
        self.reject("valid", ["snapshot", "temperature", "evidence", 0, "home"], "other")
        self.reject("valid", ["decision", "plan", "setpoint"], 25)
        self.reject("valid", ["commands", 0, "command", "task"], "B777")
        self.reject("valid", ["commands"], self.record["cases"][0]["commands"] * 2)
        self.reject("valid", ["commands", 0, "retained"], True)
        self.reject("valid", ["reviews", 1, "readings"], {})
        self.reject("valid", ["events", 0, "status", "matched"], True)
        self.reject("valid", ["events", 1, "proof", "consumed"], 1)
        self.reject("valid", ["events", 1, "proof", "at"], 1.0)
        self.reject("valid", ["events", 1, "proof", "live_binding"], 1)
        self.reject("valid", ["closure", "after"], {"result": "observed"})
        self.reject("valid", ["closure", "at"], 1.0)
        self.reject("valid", ["ended"], 1.0)

    def test_event_histories(self):
        self.reject("collision_unit", ["events", 2, "proof", "order", g.AC, "status"], "current")
        self.reject("echo_ir", ["events", 2, "states", g.IR, "attributes", "cause"], "B000")
        self.reject("late_temp", ["events", 2, "status", "reached"], True)
        self.reject("late_temp", ["events", 2, "states", g.TEMP, "registry"], ["another"])
        self.reject("late_temp", ["events", 2, "states", g.TEMP, "attributes", "value"], 23)
        self.reject("late_temp", ["events", 2, "states", g.AC, "attributes", "temperature"], 24)
        self.reject("late_temp", ["events", 3, "source_at"], 1.0)
        self.reject("late_temp", ["events", 3, "states"], {"unrelated": True})
        self.reject("late_temp", ["events", 3, "proof", "due"], 1.0)
        self.reject("late_unit", ["notices"], [])
        self.reject("late_unit", ["notices", 0, "local_only"], False)
        self.reject("late_ir", ["result"], "response_unknown")
        self.reject("cause_unit", ["events", 2, "proof", "order", g.AC, "latest"], 1.0)
        self.reject("fresh_temp", ["events", -1, "status", "reached"], None)

    def test_no_scope_drift_even_after_return(self):
        self.reject("move_unit", ["events", 1, "states"], {"unrelated": {}})
        self.reject("return_temp", ["events", 1, "proof", "live_binding"], 1)
        self.reject("move_ir", ["events", 1, "proof", "identity_changed"], False)
        self.reject("early_manual", ["events", 1, "proof", "binding_since"], 1.0)
        self.reject("pause", ["events", 1, "status", "matched"], False)
        self.reject("cancel", ["reviews", 1, "readings"], {})
        self.reject("revoke", ["events", 1, "proof", "order"], {g.AC: {"status": "late"}})
        self.reject("revise", ["events", 1, "proof", "revision"], 1)
        self.reject("rebind", ["events", 1, "proof", "version"], 1)


class Paired(unittest.TestCase):
    def test_reproduce_and_reject_mismatched_pairs(self):
        data = json.loads((DATA / "feedback-contrast.json").read_bytes())
        summary = verify_pairs.verify(data)
        self.assertEqual(summary["original"]["unjustified"], 13)
        self.assertEqual(summary["original"]["repeat_read"], 14)
        self.assertEqual(summary["revised"]["unjustified"], 0)
        self.assertEqual(summary["revised"]["repeat_read"], 0)
        for key, old, value in (
            ("case", True, "pause"),
            ("result", False, None),
            ("repeat_read", False, True),
            ("commands", True, 2),
            ("retries", False, False),
            ("ir", False, None),
        ):
            different = deepcopy(data)
            different["original" if old else "revised"]["rows"][0][key] = value
            with self.subTest(field=key), self.assertRaises(AssertionError):
                verify_pairs.verify(different)
        data["revised"]["sources"]["ha_bed.py"] = "ab" * 32
        with self.assertRaises(AssertionError):
            verify_pairs.verify(data)
