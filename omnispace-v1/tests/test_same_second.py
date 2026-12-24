"""A scheduled publication and a simulated intervention share the same cut."""

import unittest
from copy import deepcopy

from omni.bedroom import START, Scenario
from omni.simulation import act, advance, new_state, view


def run(profile="normal", **overrides):
    s = new_state(Scenario(**({"permission": "auto", "response": profile} | overrides)))
    act(s, "start")
    return s


def inject(s, action, **args):
    act(s, action, dict(task=s["task"]["id"], **args))


class SameSecond(unittest.TestCase):
    def test_presence_blocks_success_even_on_first_warm_read(self):
        original = run()
        advance(original, 14 * 60 - 1)
        for action in ("enter", "lost", "leave"):
            s = deepcopy(original)
            inject(s, action)
            t = s["task"]
            self.assertEqual(t["ended_at"], START + 14 * 60)
            self.assertEqual(t["phase"], "done" if action == "leave" else "blocked")
            self.assertEqual(t["environment"]["status"], "reached")
            self.assertEqual(s["lock"]["sent"], [t["id"]])
            self.assertEqual(sum(e["kind"] == "done" for e in t["events"]), int(action == "leave"))
            self.assertIsNone(t["notice"])
            if action != "leave":
                self.assertEqual(view(s)["evidence"]["occupied"]["validity"], "conflict")

    def test_one_sample_has_two_values_at_the_same_cut(self):
        for minutes in (14, 15):
            s = run(minutes=minutes)
            advance(s, 14 * 60 - 1)
            inject(s, "meter", value=22)
            t = s["task"]
            self.assertNotEqual(t["phase"], "done")
            self.assertEqual(view(s)["environment"], {"status": "unknown", "reason": "conflict"})
            a, b = view(s)["evidence"]["temperature"]["evidence"]
            self.assertEqual(a["observed_at"], b["observed_at"])
            self.assertNotEqual(a["event_id"], b["event_id"])
            self.assertEqual({a["value"], b["value"]}, {25.1, 22})
            self.assertEqual(bool(t["notice"]), minutes == 14)
            if minutes == 15:
                self.assertEqual(t["phase"], "tracking")
                inject(s, "meter", value=26)
                self.assertEqual(t["phase"], "done")
            advance(s, 3600)
            self.assertEqual(s["lock"]["sent"], [t["id"]])
            self.assertEqual(sum(e["kind"] == "notice" for e in t["events"]), int(minutes == 14))
            collision = next(e for e in t["events"] if e["kind"] == "temperature_conflict")
            self.assertEqual(collision["snapshot"]["temperature"]["validity"], "conflict")

    def test_observations_at_deadline_but_no_late_amendments(self):
        for last in ("report", "meter"):
            s = run("manual", minutes=1)
            if last == "meter":
                inject(s, "report")
            else:
                inject(s, "meter", value=26)
            advance(s, 58)
            late = deepcopy(s)
            params = {"value": 26} if last == "meter" else {}
            inject(s, last, **params)
            t = s["task"]
            self.assertEqual(t["ended_at"], t["deadline"])
            self.assertEqual(t["phase"], "done")
            self.assertIsNone(t["notice"])
            advance(late, 1)
            before = deepcopy(late)
            with self.assertRaises(ValueError):
                inject(late, last, **params)
            self.assertEqual(late, before)
            self.assertEqual(late["task"]["phase"], "timeout")

    def test_no_new_approval_at_expiry(self):
        s = run(permission="confirm")
        advance(s, 59)
        inject(s, "meter", value=22)
        self.assertEqual(s["task"]["phase"], "expired")
        with self.assertRaises(ValueError):
            inject(s, "confirm", member="U")
        self.assertFalse(s["lock"]["sent"])
