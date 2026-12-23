import unittest
from copy import deepcopy

from omni.bedroom import AC, START, Scenario, house, reading
from omni.simulation import TEMP, act, advance, new_state, receive, view


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.s = new_state(Scenario(permission="auto", response="manual"))
        act(self.s, "start")
        self.t = self.s["task"]
        self.event = dict(
            action_id=self.t["command"]["action_id"],
            home="lab",
            version=1,
            observed_at=START + 1,
            node=AC,
            kind="device",
            source="climate_report",
            registry=("climate", "virtual", "ac-01"),
            mode="heat",
            setpoint=26,
        )

    def do(self, action, **kwargs):
        act(self.s, action, {"task": self.t["id"], **kwargs})

    def sample(self, value, **kwargs):
        site = self.s["site"]
        site["samples"].append(reading(house(site), TEMP, value, self.s["now"], **kwargs))

    def test_typed_identity_and_real_report_required(self):
        advance(self.s, 2)
        for field, value in (
            ("home", "other"),
            ("version", True),
            ("version", 1.0),
            ("registry", 5),
            ("baseline", None),
            ("assumed", None),
            ("assumed", 0),
            ("simulated_ok", True),
            ("source", "cached"),
            ("setpoint", True),
            ("assumed_state", True),
        ):
            with self.subTest(field=field, value=value):
                self.assertFalse(receive(deepcopy(self.s), self.event | {field: value}))
        for key in ("home", "action_id", "node", "registry", "source", "observed_at", "version"):
            event = self.event.copy()
            del event[key]
            with self.subTest(missing=key):
                self.assertFalse(receive(deepcopy(self.s), event))
        self.assertFalse(receive(self.s, None))
        self.assertTrue(receive(self.s, self.event))
        self.assertEqual(self.t["device"]["received_at"], START + 2)

    def test_lost_packet_cannot_return_as_a_fresh_report(self):
        advance(self.s, 122)
        self.assertFalse(receive(self.s, self.event))
        self.assertIsNone(self.t["device"])

    def test_level_before_ir_does_not_prevent_stronger_evidence(self):
        self.do("level")
        self.do("ir")
        self.do("level")
        self.do("ir")
        self.assertEqual(self.t["gateway"]["result"], "transmitted_only")
        receipts = [e for e in self.t["events"] if e["kind"] == "gateway"]
        self.assertEqual([r["result"] for r in receipts], ["output_level_only", "transmitted_only"])
        self.assertIsNone(self.t["device"])
        self.assertIsNone(self.t["ambient"])
        self.assertEqual(self.s["lock"]["sent"], ["S001"])

    def test_unattributed_gateway_and_assumed_echo_do_not_confirm(self):
        advance(self.s, 2)
        event = dict(
            action_id=self.t["command"]["action_id"],
            home="lab",
            version=1,
            observed_at=START + 1,
            node=AC,
            kind="gateway",
            result="transmitted_only",
            source="virtual_gateway",
        )
        for value in (
            {"source": "climate_report"},
            {"assumed": True},
            {"baseline": True},
            {"home": "other"},
            {"version": True},
        ):
            self.assertFalse(receive(deepcopy(self.s), event | value))
        self.assertTrue(receive(self.s, event))
        self.assertIsNone(self.t["device"])

    def test_newer_measurement_replaces_previous_goal_at_join(self):
        self.do("meter", value=26)
        advance(self.s, 1)
        self.sample(22)
        self.do("report")
        self.assertEqual(self.t["phase"], "tracking")
        self.assertEqual(self.t["ambient"]["value"], 22)
        self.assertEqual(self.t["ambient"]["at"], START + 2)
        self.assertEqual(view(self.s)["environment"]["status"], "outside")
        self.do("meter", value=25)
        self.assertEqual(self.t["phase"], "done")
        self.assertEqual(self.t["environment"]["status"], "reached")

    def test_expired_ambient_is_history_only(self):
        self.do("meter", value=26)
        advance(self.s, 120)
        self.assertEqual(view(self.s)["environment"]["status"], "reached")
        self.do("report")
        result = view(self.s)["environment"]
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["reason"], "stale")
        self.assertTrue(self.t["ambient"]["reached"])
        advance(self.s, 900)
        self.assertEqual(self.t["environment"]["status"], "unknown")
        self.assertIn("室温结果未知", self.t["reason"])
        self.assertFalse(self.t["notice"]["delivered"])

    def test_no_goal_from_baseline_or_conflicting_latest_measurements(self):
        for conflict in (True, False):
            with self.subTest(conflict=conflict):
                self.s = new_state(Scenario(permission="auto", response="manual"))
                act(self.s, "start")
                self.t = self.s["task"]
                self.do("meter", value=26)
                advance(self.s, 1)
                self.sample(26, baseline=not conflict)
                if conflict:
                    self.sample(22, event_id="simultaneous")
                self.do("report")
                self.assertEqual(self.t["phase"], "tracking")
                self.assertEqual(view(self.s)["environment"]["status"], "unknown")
                self.assertEqual(self.s["lock"]["sent"], ["S001"])

    def test_only_explicit_start_and_expected_action_fields(self):
        s = new_state(Scenario(permission="auto"))
        for data in (
            {"source": "water"},
            {"trigger": "inferred"},
            {"task": "S001"},
            {"member": "V"},
            {"event": True},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                act(deepcopy(s), "start", data)
        act(s, "start", {"autoplay": True})
        self.assertEqual(s["lock"]["sent"], ["S001"])
        with self.assertRaises(ValueError):
            act(s, "start", {"task": "S000"})
        with self.assertRaises(ValueError):
            act(s, "cancel", {"task": "S001", "replace": True})
        self.assertEqual(s["task"]["phase"], "tracking")
