"""Falsify one part of an archived MQTT observation at a time."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from tools.verify_order import verify

DATA = Path(__file__).resolve().parents[1] / "data/order.json"


class TrialEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = json.loads(DATA.read_bytes())
        cls.at = {r["profile"]: i for i, r in enumerate(cls.evidence["cases"])}

    def reject(self, path, value):
        data = deepcopy(self.evidence)
        target = data
        *parts, last = path
        for part in parts:
            target = target[part]
        target[last] = value
        with self.subTest(path=path), self.assertRaises(AssertionError):
            verify(data)

    def trial(self, name):
        return self.evidence["cases"][self.at[name]]

    def tamper(self, name, path, value):
        self.reject(("cases", self.at[name], *path.split(".")), value)

    def test_coverage_and_no_replay(self):
        summary = verify(self.evidence)
        self.assertEqual(summary["trials"], 120)
        self.assertEqual(summary["cycles"], 5)
        self.assertEqual(summary["changes"], 30)
        self.assertEqual(summary["post_recheck"], 0)
        self.assertEqual(summary["rejected_commands"], 0)
        self.assertEqual(
            summary["first"],
            {
                "sent": 60,
                "late_sample": 15,
                "unconfirmed_sample": 15,
                "sample_conflict": 30,
            },
        )

    def test_selection_and_scope(self):
        self.reject(("rounds",), 1)
        self.reject(("cases", 22), self.evidence["cases"][24])
        self.reject(("seed",), 19)
        self.reject(("sources", "gate.py"), "1" * 64)
        self.reject(("loopback",), [])
        self.reject(("role",), "owner")
        self.reject(("external_messages",), False)
        self.reject(("cases", 1, "snapshot"), "future")
        self.tamper("same", "cycle", True)
        self.tamper("same", "first.targets", ["climate.unrelated"])

    def test_temporal_order(self):
        for profile in ("same", "fresh", "echo", "late", "before"):
            i = self.at[profile]
            sample = self.trial(profile)["samples"][0]
            path = ("cases", i, "samples", 1)
            self.reject((*path, "serial"), sample["serial"])
            self.reject((*path, "reported"), sample["sampled"] - 1)
            self.reject((*path, "seen"), sample["sampled"])
            wrong = sample["sampled"] + (0.000001 if profile in ("same", "echo", "before") else 0)
            self.reject((*path, "sampled"), wrong)
        self.tamper("before", "confirmed", self.trial("before")["samples"][0]["sampled"])
        self.tamper("same", "first.at", self.trial("same")["expires"])
        self.tamper("late", "refreshed.sampled", self.trial("late")["read"])

    def test_identity_and_new_measurement_required(self):
        self.tamper("moved", "move.away", self.trial("moved")["read"])
        self.tamper("moved", "first.since", self.trial("moved")["samples"][0]["sampled"])
        self.tamper("restored", "first.identity_changed", True)
        self.tamper("restored", "follow.version", self.trial("restored")["version"] - 1)
        for profile in ("late", "same", "moved", "restored", "recovered"):
            key = self.trial(profile)["key"]
            self.reject(("cases", self.at[profile], "first", "order", key, "status"), "valid")
            self.reject(("cases", self.at[profile], "first", "readings", key, "sampled"), 0)
        replay = deepcopy(self.trial("echo"))
        replay["version"] += 2
        replay["first"]["version"] = replay["version"]
        self.reject(("cases", self.at["echo"]), replay)

    def test_wire_oracle(self):
        self.reject(("commands",), 0)
        self.tamper("same", "first.result", "sent")
        self.reject(("cases", 0, "first", "types", "sensor.omni_bed_meter"), 1)
        self.tamper("before", "follow.count", 1)
        self.tamper("echo", "follow.readings", {})
        self.tamper("moved", "follow.order", {})
        self.tamper("late", "commands", self.trial("echo")["commands"])
        self.tamper("restored", "follow.result", "sent")
        self.tamper("fresh", "first.count", True)
        wire = ("cases", self.at["fresh"], "commands", 0)
        self.reject((*wire, "qos"), False)
        self.reject((*wire, "retained"), True)
        self.reject((*wire, "command", "task"), self.trial("echo")["task"])
        self.reject((*wire, "command", "setpoint"), 27)
        self.reject((*wire, "command", "entity"), "climate.omni_bed_unit")
        self.reject((*wire, "received"), self.trial("fresh")["follow"]["at"])
