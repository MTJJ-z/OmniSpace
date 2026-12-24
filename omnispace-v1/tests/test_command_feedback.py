"""Distinguish receipt history from the paired, independently visible device state."""

import json
import unittest
from copy import deepcopy

from omni.bedroom import START, Scenario, house, reading
from omni.simulation import act, advance, new_state, receive, view


def play(profile="manual"):
    s = new_state(Scenario(permission="auto", response=profile))
    act(s, "start")
    advance(s, 6)
    return s


def packet(s, sample, channel="device", **changes):
    command = s["task"]["command"]
    payload = (
        dict(source="virtual_gateway", result="transmitted_only")
        if channel == "gateway"
        else dict(
            source="climate_report",
            registry=list(command["plan"]["registry"]),
            mode="heat",
            setpoint=26,
        )
    )
    return (
        dict(
            kind=channel,
            home="lab",
            node=command["plan"]["node"],
            action_id=command["action_id"],
            version=1,
            observed_at=START + sample,
            **payload,
        )
        | changes
    )


def meter(s, value=26):
    act(s, "meter", dict(task=s["task"]["id"], value=value))


class Replies(unittest.TestCase):
    def test_contradiction_and_late_data_require_a_fresh_paired_sample(self):
        for sample, mode, degree in ((4, "heat", 24), (4, "cool", 26), (2, "heat", 24)):
            s = play()
            original = packet(s, 4)
            self.assertTrue(receive(s, original))
            self.assertFalse(receive(s, packet(s, sample, mode=mode, setpoint=degree)))
            self.assertFalse(receive(s, original))
            s = json.loads(json.dumps(s))
            t = s["task"]
            meter(s)
            self.assertEqual(view(s)["device_state"]["reason"], "conflict" if sample == 4 else "late")
            self.assertIsNone(t["device"])
            self.assertEqual(t["phase"], "tracking")
            self.assertFalse(receive(s, original))
            self.assertEqual(sum(e["kind"] == "contested" for e in t["events"]), 1)
            self.assertTrue(receive(s, packet(s, 7)))
            self.assertEqual(t["phase"], "done")
            self.assertEqual(s["lock"]["sent"], [t["id"]])
            frozen = deepcopy(s)
            self.assertFalse(receive(s, packet(s, 7, mode="cool")))
            self.assertEqual(s, frozen)

    def test_ir_never_supplies_the_appliance_observation(self):
        for reverse in (False, True):
            s = play()
            full = packet(s, 3, "gateway")
            level = full | {"result": "output_level_only"}
            first, second = (level, full) if reverse else (full, level)
            self.assertTrue(receive(s, first))
            self.assertFalse(receive(s, second))
            self.assertIsNone(s["task"]["gateway"])
            meter(s)
            self.assertEqual(s["task"]["phase"], "tracking")
            self.assertTrue(receive(s, packet(s, 7)))
            self.assertEqual(s["task"]["phase"], "done")
            self.assertIsNone(s["task"]["gateway"])

    def test_malformed_packets_cannot_erase_or_create_a_valid_receipt(self):
        for channel in ("gateway", "device"):
            s = play()
            msg = packet(s, 4, channel)
            self.assertTrue(receive(s, msg))
            if channel == "device":
                msg["registry"].clear()
            good = packet(s, 4, channel)
            self.assertFalse(receive(s, good))
            frozen = deepcopy(s)
            alternate = good | (
                {"result": "output_level_only"} if channel == "gateway" else {"setpoint": 23}
            )
            for bad in [
                {"version": True},
                {"version": 2},
                {"observed_at": START + 7},
                {"observed_at": START},
                {"home": "other"},
                {"node": "ha/not-it"},
                {"action_id": "S022/heat"},
                {"source": "planner"},
                {"assumed": True},
                {"baseline": True},
                {"baseline": 0},
                {"received_at": START + 1},
                {"kind": None},
                {"registry": ["unrelated"]},
                {"setpoint": 26.7, "extra": 1},
            ]:
                self.assertFalse(receive(s, alternate | bad))
                self.assertEqual(s, frozen, bad)
            advance(s, 1)
            self.assertEqual(receive(s, packet(s, 7, channel)), channel == "device")
            # A re-delivery of an earlier known observation must not mask the latest.
            latest = deepcopy(s)
            self.assertFalse(receive(s, good))
            self.assertEqual(s, latest)

    def test_weaker_gateway_reads_do_not_invent_a_second_emission(self):
        s = play()
        self.assertTrue(receive(s, packet(s, 2, "gateway")))
        less = packet(s, 3, "gateway", result="output_level_only")
        self.assertFalse(receive(s, less))
        self.assertFalse(receive(s, packet(s, 4, "gateway")))
        s = json.loads(json.dumps(s))
        t = s["task"]
        self.assertFalse(receive(s, less))
        self.assertEqual(t["gateway"]["observed_at"], START + 2)
        self.assertEqual(sum(e["kind"] == "gateway" for e in t["events"]), 1)
        # Two different claims about the latest timestamp are still contested.
        self.assertFalse(receive(s, packet(s, 4, "gateway", result="output_level_only")))
        self.assertIsNone(t["gateway"])
        self.assertEqual(t["response_order"]["gateway"]["status"], "conflict")
        self.assertTrue(receive(s, packet(s, 5, "gateway")))
        self.assertEqual(t["gateway"]["observed_at"], START + 5)
        self.assertEqual(s["lock"]["sent"], ["S001"])

    def test_no_cross_site_replay_under_old_grant(self):
        for field, changes in (
            ("site", {"version": 2}),
            ("site", {"online": False}),
            ("site", {"paused": True}),
            ("lock", {"paused": True}),
            ("lock", {"sent": []}),
            ("lock", {"stopped": ["S001"]}),
            ("task", {"member": "V"}),
            ("task", {"room": ""}),
            ("permit", {"mode": "observe"}),
            ("permit", {"revision": True}),
            ("permit", {"revision": 2}),
        ):
            s = play()
            target = s["site"]["permit"] if field == "permit" else s[field]
            target.update(changes)
            for channel in ("device", "gateway"):
                self.assertFalse(receive(s, packet(s, 5, channel)), (field, changes))
                self.assertIsNone(s["task"][channel])

    def test_ttl_separates_historical_response_from_current_confirmation(self):
        for age in (120, 121):
            s = play()
            self.assertTrue(receive(s, packet(s, 6)))
            advance(s, age - 1)
            meter(s)
            t = s["task"]
            self.assertTrue(t["device"]["matched"])
            self.assertEqual(t["phase"], "done" if age == 120 else "tracking")
            if age == 121:
                self.assertEqual(view(s)["device_state"]["reason"], "stale")
                self.assertTrue(view(s)["environment"]["reached"])
                self.assertFalse(receive(s, packet(s, 6, "gateway")))
                advance(s, 900)
                self.assertEqual(t["phase"], "timeout")
                self.assertIn("曾回报", t["reason"])
                self.assertEqual(t["device_state"]["reason"], "stale")
                # The independent temperature also expires before the final cut.
                self.assertEqual(t["environment"]["reason"], "stale")
                self.assertFalse(t["notice"]["delivered"])
                self.assertEqual(sum(e["kind"] == "notice" for e in t["events"]), 1)
            self.assertEqual(s["lock"]["sent"], [t["id"]])

    def test_never_combine_modes_and_setpoints_from_different_samples(self):
        for changes, reason in (
            ([("state", "heat")], "partial"),
            ([("temperature", 26)], "partial"),
            ([("state", "heat"), ("temperature", 24)], "mismatch"),
        ):
            s = play()
            self.assertTrue(receive(s, packet(s, 4)))
            graph = house(s["site"])
            for attr, value in changes:
                s["site"]["samples"].append(
                    reading(graph, "climate.master", value, s["now"], attribute=attr)
                )
            meter(s)
            self.assertEqual(s["task"]["phase"], "tracking")
            state = view(s)["device_state"]
            self.assertEqual(state.get("reason", state["status"]), reason)
            self.assertTrue(receive(s, packet(s, 7)))
            self.assertEqual(s["task"]["phase"], "done")

    def test_regular_observations_verify_without_creating_new_replies(self):
        s = play("normal")
        advance(s, 900)
        t = s["task"]
        self.assertEqual(t["phase"], "done")
        self.assertEqual(t["device"]["observed_at"], START + 5)
        self.assertEqual(t["device_state"]["at"], t["ended_at"])
        self.assertEqual(sum(e["kind"] == "device" for e in t["events"]), 1)

    def test_later_meter_cannot_turn_uncertain_device_data_into_success(self):
        s = play()
        self.assertTrue(receive(s, packet(s, 4)))
        self.assertFalse(receive(s, packet(s, 4, setpoint=24)))
        advance(s, 890)
        meter(s)
        advance(s, 300)
        self.assertEqual(s["task"]["phase"], "timeout")
        self.assertIsNone(s["task"]["notice"])
        self.assertIn("响应未知", s["task"]["reason"])
        self.assertEqual(len(s["lock"]["sent"]), 1)
