"""Negative controls must fail on altered timelines or extra disclosures."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from tools.verify_signals import verify

DATA = Path(__file__).resolve().parents[1] / "data/ambient.json"


class Signals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(DATA.read_bytes())

    def test_full_window_counters_and_distinct_identity(self):
        summary = verify(self.record)
        self.assertEqual(summary["before_start"], 0)
        self.assertGreaterEqual(summary["water_seconds"], 65)
        self.assertEqual(summary["commands"], 1)
        self.assertEqual(summary["sent_after_takeover"], 0)
        self.assertEqual(summary["remaining_after_withdrawal"], 0)
        lamps = [r for r in self.record["cuts"] if r["group"] == "lamp"]
        self.assertEqual([r["facts"]["light"]["value"] for r in lamps], [False, True, False])
        self.assertTrue(
            any(
                a["entity"] == b["entity"]
                and int(a["occurred"]) == int(b["occurred"])
                and a["state"] != b["state"]
                for a, b in zip(self.record["events"], self.record["events"][1:], strict=False)
            )
        )

    def reject(self, path, change):
        record = deepcopy(self.record)
        *keys, k = path
        row = record
        for key in keys:
            row = row[key]
        row[k] = change
        with self.subTest(path=path), self.assertRaises(AssertionError):
            verify(record)

    def test_reading_time_and_checkpoint(self):
        self.reject(("events", 0, "observed"), self.record["events"][0]["received"])
        self.reject(("events", 0, "accepted"), self.record["events"][0]["available"] + 1)
        self.reject(("events", 1, "event"), self.record["events"][0]["event"])
        self.reject(("events", 2, "state"), "on")
        self.reject(("events", 3, "baseline"), False)
        self.reject(("cuts", 1, "count"), 6)
        self.reject(("cuts", 4, "mark"), 4)
        self.reject(("cuts", 9, "facts", "light", "value"), True)
        self.reject(("cuts", 25, "facts", "water", "validity"), "valid")
        self.reject(("cuts", 26, "gaps"), [])
        self.reject(("cuts", 36, "facts", "water"), self.record["cuts"][33]["facts"]["water"])
        self.reject(("epochs", 1, "bound", 0, "registry"), "a" * 64)
        self.reject(("hold_seconds",), 1)

    def test_read_scope_and_usage(self):
        self.reject(("role",), "owner")
        self.reject(("client_methods", "call_service"), 1)
        self.reject(("epochs", 2, "requested"), self.record["epochs"][1]["requested"])
        self.reject(("cuts", 12, "proof", "outside_state"), "on")
        self.reject(("events", 8, "context"), "extra")
        self.reject(("events", 5, "entity"), "binary_sensor.omni_kitchen_water")
        self.reject(("training_denied",), False)
        self.reject(("deletion", "remaining"), 1)
        self.reject(("deletion", "reader_closed"), False)
        self.reject(("deletion", "training_denied"), 1)
        self.reject(("external_messages",), False)

    def test_phantom_trigger_and_command_reuse(self):
        self.reject(("cuts", 12, "audit", "tasks"), 1)
        self.reject(("cuts", 19, "audit", "commands"), 1)
        self.reject(("cuts", 37, "branch"), "quiet")
        self.reject(("cuts", 47, "proof", "permission"), "observe")
        self.reject(("cuts", 48, "proof", "qos"), True)
        self.reject(("cuts", 48, "proof", "command", "task"), "B003")
        self.reject(("cuts", 48, "proof", "command", "setpoint"), 23)
        self.reject(("cuts", 48, "proof", "received"), self.record["cuts"][43]["at"])
        self.reject(("cuts", 49, "proof", "result"), "sent")
        self.reject(("cuts", 50, "proof", "cause"), "automation")
        self.reject(("cuts", 52, "audit", "commands"), 2)
        self.reject(("cuts", 54, "proof", "begin"), "armed")
        self.reject(("final", "tasks"), 2)
