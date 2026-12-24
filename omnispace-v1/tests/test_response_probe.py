"""A batch becomes visible only once, to its own manual tracking episode."""

import json
import unittest
from copy import deepcopy
from itertools import product

from omni.bedroom import START, Scenario
from omni.response_probe import CHANNELS, PATTERNS
from omni.simulation import act, advance, new_state, view


def manual(**options):
    s = new_state(Scenario(**({"response": "manual", "permission": "auto"} | options)))
    act(s, "start")
    return s


def send(s, action, **fields):
    act(s, action, dict(task=s["task"]["id"], **fields))


def try_pair(s, channel, pattern):
    send(s, "probe", channel=channel, pattern=pattern)
    return next(row for row in reversed(s["task"]["events"]) if row["kind"] == "probe")


def supply(s, channel):
    if channel == "meter":
        send(s, "meter", value=26)
    else:
        send(s, {"device": "report", "gateway": "ir"}[channel])


class Pairs(unittest.TestCase):
    def test_same_samples_reversed_on_one_cut(self):
        def comparable(e):
            return [{k: v for k, v in row.items() if k != "accepted"} for row in e["arrivals"]]

        for channel in CHANNELS:
            a, b = manual(), manual()
            good = try_pair(a, channel, "ordered")
            late = try_pair(b, channel, "late")
            self.assertEqual(comparable(good), list(reversed(comparable(late))))
            self.assertEqual(good["status"], "current")
            self.assertEqual(late["status"], "late")
            for sample in late["arrivals"]:
                self.assertGreater(sample["observed_at"], START)
                self.assertLessEqual(sample["observed_at"], sample["received_at"])
                self.assertEqual(sample["received_at"], START + 2)
            self.assertEqual(a["task"]["phase"], "tracking")
            self.assertEqual(b["task"]["phase"], "tracking")
            self.assertEqual(b["lock"]["sent"], ["S001"])

    def test_resolve_before_any_completion_in_either_join_order(self):
        for channel, pattern, first in product(("meter", "device"), PATTERNS, (True, False)):
            with self.subTest(channel=channel, pattern=pattern, first=first):
                s = manual()
                other = "meter" if channel == "device" else "device"
                if first:
                    supply(s, other)
                attempt = try_pair(s, channel, pattern)
                if not first:
                    supply(s, other)
                s = json.loads(json.dumps(s))
                t = s["task"]
                contested = pattern in ("late", "conflict")
                self.assertEqual(t["phase"], "tracking" if contested else "done")
                self.assertEqual(attempt["status"], pattern if contested else "current")
                if contested:
                    live = view(s)["device_state" if channel == "device" else "environment"]
                    self.assertEqual(live, {"status": "unknown", "reason": pattern})
                    self.assertFalse(any(e["kind"] == "done" for e in t["events"]))
                    self.assertIsNone(t["notice"])
                    supply(s, channel)
                self.assertEqual(t["phase"], "done")
                self.assertEqual(t["device_state"]["status"], "matched")
                self.assertEqual(t["environment"]["status"], "reached")
                self.assertEqual(sum(e["kind"] == "done" for e in t["events"]), 1)
                self.assertEqual(s["lock"]["sent"], ["S001"])
                before = deepcopy(s)
                with self.assertRaises(ValueError):
                    try_pair(s, channel, pattern)
                self.assertEqual(before, s)

    def test_gateway_cannot_complete_a_task_and_echoes_do_not_get_two_votes(self):
        for channel in CHANNELS:
            s = manual()
            row = try_pair(s, channel, "echo")
            self.assertEqual([e["accepted"] for e in row["arrivals"]], [True, False])
            kind = "temperature" if channel == "meter" else channel
            self.assertEqual(sum(e["kind"] == kind for e in s["task"]["events"]), 1)
            if channel == "gateway":
                self.assertEqual(s["task"]["gateway"]["result"], "transmitted_only")
            else:
                field = "mode" if channel == "device" else "temperature"
                self.assertEqual(len(view(s)["evidence"][field]["evidence"]), 1)
        for pattern in PATTERNS:
            s = manual()
            supply(s, "gateway")
            attempt = try_pair(s, "gateway", pattern)
            if pattern in ("conflict", "late"):
                self.assertIsNone(s["task"]["gateway"])
                self.assertEqual(attempt["status"], pattern)
                supply(s, "gateway")
            self.assertEqual(s["task"]["gateway"]["result"], "transmitted_only")
            supply(s, "meter")
            self.assertEqual(s["task"]["phase"], "tracking")
            self.assertIsNone(s["task"]["device"])
            supply(s, "device")
            self.assertEqual(s["task"]["phase"], "done")
            self.assertEqual(s["lock"]["sent"], ["S001"])

    def test_bad_choice_cannot_advance_or_bypass_authority(self):
        valid = {"channel": "device", "pattern": "ordered"}
        for args in [
            {"channel": None},
            {"channel": "other"},
            {"channel": ["gateway"]},
            {"pattern": 1},
            {"pattern": {}},
            {"pattern": "latest"},
            {"value": 26},
            {"action_id": "S001/heat"},
            {"seconds": 0},
            {"mode": "cool"},
            {"autoplay": True},
        ]:
            s = manual()
            before = deepcopy(s)
            with self.assertRaises(ValueError):
                send(s, "probe", **(valid | args))
            self.assertEqual(before, s)
        for s in (
            manual(response="normal"),
            manual(permission="confirm"),
            manual(hold=True),
            manual(permission="observe"),
        ):
            before = deepcopy(s)
            with self.assertRaises(ValueError):
                send(s, "probe", **valid)
            self.assertEqual(before, s)
        for action in (
            "reboot",
            "swap",
            "rename",
            "offline",
            "revoke",
            "cancel",
            "takeover",
            "pause",
            "enter",
        ):
            s = manual()
            send(s, action)
            before = deepcopy(s)
            with self.assertRaises(ValueError):
                send(s, "probe", **valid)
            self.assertEqual(before, s)

    def test_both_reports_must_fit_in_window_and_timeout_has_at_most_one_notice(self):
        for pattern in PATTERNS:
            s = manual(minutes=1)
            advance(s, 57)
            supply(s, "device")
            try_pair(s, "meter", pattern)
            advance(s, 900)
            done = pattern in ("echo", "ordered")
            self.assertEqual(s["task"]["ended_at"], START + 60)
            self.assertEqual(s["task"]["phase"], "done" if done else "timeout")
            self.assertEqual(sum(e["kind"] == "notice" for e in s["task"]["events"]), int(not done))
            if not done:
                self.assertFalse(s["task"]["notice"]["delivered"])
        s = manual(minutes=1)
        advance(s, 59)
        before = deepcopy(s)
        with self.assertRaises(ValueError):
            try_pair(s, "device", "conflict")
        self.assertEqual(before, s)

    def test_previously_reached_reading_cannot_cover_a_later_gap(self):
        s = manual()
        supply(s, "meter")
        previous = deepcopy(s["task"]["ambient"])
        try_pair(s, "meter", "late")
        supply(s, "device")
        self.assertEqual(s["task"]["phase"], "tracking")
        # Object value is the latest by sample time. The task also requires ordered arrival.
        self.assertEqual(view(s)["evidence"]["temperature"]["value"], 26)
        self.assertEqual(view(s)["environment"]["reason"], "late")
        self.assertEqual(s["task"]["ambient"], previous)
        supply(s, "meter")
        self.assertEqual(s["task"]["phase"], "done")
