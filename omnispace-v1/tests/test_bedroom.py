import json
import unittest
from copy import deepcopy
from dataclasses import replace

from omni.bedroom import AC, MASTER, START, Scenario, house, inspect, propose
from omni.executor import dispatch
from omni.simulation import act, advance, interrupt, new_state, receive, view


class Bedroom(unittest.TestCase):
    def start(self, permission="auto", **opts):
        self.s = s = new_state(Scenario(permission=permission, **opts))
        self.assertIsNone(s["task"])
        act(s, "start")
        return s["task"]

    def do(self, action, **fields):
        act(self.s, action, {"task": self.s["task"]["id"], **fields})

    def count(self, n):
        t = self.s["task"]
        self.assertEqual(sum(e["kind"] == "sent" for e in t["events"]), n)
        self.assertEqual(self.s["lock"]["sent"].count(t["id"]), n)
        self.assertEqual(t["command"] is not None, bool(n))

    def test_no_implicit_trigger_or_grant(self):
        s = new_state()
        self.assertEqual(view(s)["scenario"]["permission"], "observe")
        for bad in ("occupancy", "start_by_water", "shower_guess", "device/set", "authorize"):
            with self.assertRaises(ValueError):
                act(s, bad, {"task": None})
        self.assertIsNone(s["task"])
        act(s, "start")
        self.assertEqual(s["task"]["phase"], "skip")
        self.assertIsNone(s["task"]["command"])

    def test_transition_starts_clock_atomically(self):
        self.s = new_state(Scenario(permission="confirm"))
        act(self.s, "start", {"autoplay": True})
        self.assertEqual(self.s["speed"], 1)
        self.do("confirm", member="U", autoplay=True)
        self.assertEqual(self.s["speed"], 60)
        self.do("speed", value=0)
        self.do("start", autoplay=True)
        self.assertEqual(self.s["speed"], 0)
        self.do("takeover")
        self.do("start", autoplay=True)
        self.assertEqual(self.s["speed"], 0)
        self.count(1)
        for mode in ("hold", "manual"):
            self.s = new_state(
                Scenario(
                    permission="confirm",
                    hold=mode == "hold",
                    response="manual" if mode == "manual" else "normal",
                )
            )
            act(self.s, "start", {"autoplay": True})
            self.do("confirm", member="U", autoplay=True)
            self.assertEqual(self.s["speed"], 0)
            if mode == "hold":
                self.count(0)
                self.do("enter")
                self.do("execute", autoplay=True)
                self.count(0)
                self.assertEqual(self.s["task"]["phase"], "blocked")
            else:
                self.count(1)

    def test_exactly_one_four_levels(self):
        t = self.start()
        self.assertEqual(t["command"]["mode"], "heat")
        self.assertEqual(t["command"]["setpoint"], 26)
        self.assertEqual(t["command"]["transport"], "virtual")
        self.assertIsNone(t["gateway"])
        self.assertIsNone(t["device"])
        advance(self.s, 2)
        self.assertEqual(t["gateway"]["result"], "transmitted_only")
        self.assertIsNone(t["device"])
        advance(self.s, 3)
        self.assertTrue(t["device"]["matched"])
        self.assertIsNone(t["ambient"])
        act(self.s, "start")
        advance(self.s, 900)
        self.assertEqual(t["phase"], "done")
        self.assertGreater(t["ended_at"], t["device"]["observed_at"])
        self.assertEqual(t["ambient"]["source"], "ha/master-temp")
        self.assertTrue(25 <= t["ambient"]["value"] <= 27)
        self.assertIsNone(t["notice"])
        act(self.s, "start")
        self.count(1)

    def test_observation_refresh_is_not_a_new_reply(self):
        for response in ("normal", "cold", "temperature_only"):
            task = self.start(response=response)
            advance(self.s, 360)
            claims = inspect(self.s["site"], self.s["now"])
            self.assertFalse(claims.occupied.value)
            self.assertTrue(claims.occupied.valid)
            if response == "temperature_only":
                self.assertFalse(claims.ac_mode.valid)
                self.assertIsNone(task["device"])
            else:
                self.assertEqual(claims.ac_mode.value, "heat")
                self.assertEqual(task["device"]["observed_at"], START + 5)
                self.assertEqual(sum(e["kind"] == "device" for e in task["events"]), 1)
            self.count(1)

    def test_comfort_and_hot(self):
        for c in (25, 25.5, 26, 27, 27.1, 30):
            t = self.start(temperature=c)
            self.assertEqual(t["phase"], "comfortable" if c <= 27 else "skip")
            self.count(0)
        self.assertEqual(self.start(temperature=24, lower=23)["phase"], "comfortable")
        self.assertEqual(self.start(temperature=25, lower=26)["phase"], "tracking")

    def test_never_assume_empty_or_verified(self):
        for key, options in [
            ("occupancy", ("unknown", "occupied", "stale", "conflict", "assumed")),
            ("quality", ("missing", "stale", "unverified", "unsampled", "assumed", "conflict")),
            ("device", ("offline", "ir", "unknown", "absent", "already_on")),
            ("paused", (True,)),
            ("member", ("unknown", "V")),
            ("permission", ("observe",)),
        ]:
            for option in options:
                with self.subTest(key=key, option=option):
                    t = self.start(**{key: option})
                    self.assertEqual(t["phase"], "skip")
                    self.assertIsNotNone(t["ended_at"])
                    self.assertIn("snapshot", t["events"][1])
                    self.count(0)

    def test_ask_room_and_ambiguous_device(self):
        t = self.start(room="", device="ambiguous")
        self.assertEqual(t["phase"], "ask_room")
        self.do("choose", room=MASTER)
        self.assertEqual(t["phase"], "ask_target")
        self.count(0)
        self.do("select", node=AC)
        self.count(1)
        t = self.start(device="ambiguous")
        self.do("select", node="ha/other")
        self.assertEqual(t["phase"], "skip")
        self.count(0)
        t = self.start(room="")
        advance(self.s, 60)
        self.assertEqual(t["phase"], "expired")
        self.count(0)

    def test_per_action_and_who(self):
        t = self.start("confirm")
        for _ in range(3):
            act(self.s, "start")
        self.assertEqual(sum(e["kind"] == "ask" for e in t["events"]), 1)
        with self.assertRaises(ValueError):
            self.do("confirm", member="V")
        with self.assertRaises(ValueError):
            self.do("confirm", member="U", task="S999")
        advance(self.s, 59)
        self.do("confirm", member="U")
        self.count(1)
        self.do("cancel")
        self.do("next")
        act(self.s, "start")
        self.assertEqual(self.s["task"]["phase"], "confirm")
        self.count(0)
        advance(self.s, 60)
        with self.assertRaises(ValueError):
            self.do("confirm", member="U")
        self.assertEqual(self.s["task"]["phase"], "expired")
        self.count(0)

    def test_held_consent_rechecks_original_window(self):
        t = self.start("confirm", hold=True)
        advance(self.s, 10)
        self.do("confirm", member="U")
        advance(self.s, 49)
        self.do("execute")
        self.assertEqual(t["phase"], "tracking")
        self.count(1)
        t = self.start("confirm", hold=True)
        advance(self.s, 59)
        self.do("confirm", member="U")
        advance(self.s, 1)
        self.assertEqual(t["phase"], "expired")
        self.count(0)
        for bad in (START - 1, START + 2, True, None):
            t = self.start("confirm", hold=True)
            self.do("confirm", member="U")
            t["confirmation"]["at"] = bad
            self.do("execute")
            self.assertEqual(t["phase"], "blocked")
            self.count(0)
        t = self.start("confirm", hold=True)
        self.do("confirm", member="U")
        self.do("enter")
        self.do("execute")
        self.assertIn("无人", t["reason"])
        self.count(0)

    def test_recheck_after_change(self):
        for action, data in (("enter", {}), ("lost", {}), ("meter", dict(value=26))):
            t = self.start("confirm")
            self.do(action, **data)
            self.do("confirm", member="U")
            self.assertEqual(t["phase"], "blocked")
            self.count(0)
        for action in ("cancel", "pause", "takeover", "offline", "revoke", "swap", "rename", "reboot"):
            t = self.start(hold=True)
            old = house(self.s["site"]).lookup("climate.master").registry
            self.do(action)
            act(self.s, "start")
            with self.assertRaises(ValueError):
                self.do("execute")
            self.count(0)
            if action == "rename":
                self.assertEqual(house(self.s["site"]).lookup("climate.master_renamed").registry, old)
            if action == "swap":
                self.assertNotEqual(house(self.s["site"]).lookup("climate.master").registry, old)
            self.assertTrue(t["ended_at"])

    def test_keep_ha_clock_resolution_without_accepting_malformed_deadlines(self):
        task = self.start("confirm")
        site = self.s["site"]
        point = START + 0.975
        scene = inspect(site, point)
        # Simulator time is integer. A mixed clock is invalid and must fail closed.
        self.assertIsNone(propose(task, scene).plan)

        def with_deadline(expires):
            return replace(scene, permit=replace(scene.permit, expires=expires))

        accepted = propose(task, with_deadline(point + 60))
        self.assertEqual(accepted.choice, "confirm")
        self.assertEqual(accepted.plan.expires - point, 60)
        for bad in (point, False, float("inf"), float("nan"), int(point) + 60):
            self.assertIsNone(propose(task, with_deadline(bad)).plan)

    def test_never_ask_for_actions_outside_the_grant(self):
        for mode in ("auto", "confirm"):
            for field, bad in (
                ("home", "other"),
                ("room", "room:living"),
                ("action", "set_cool"),
                ("setpoint", 24),
                ("setpoint", 26.0),
                ("revision", True),
                ("version", True),
            ):
                with self.subTest(mode=mode, field=field, bad=bad):
                    self.s = new_state(Scenario(permission=mode))
                    self.s["site"]["permit"][field] = bad
                    act(self.s, "start")
                    task = self.s["task"]
                    self.assertEqual(task["phase"], "skip")
                    self.assertIsNone(task["plan"])
                    self.assertFalse(any(e["kind"] == "ask" for e in task["events"]))
                    self.count(0)

    def test_cannot_inject_an_authorization_or_cross_binding(self):
        for field, value in dict(
            task_id="stolen",
            home="h",
            room="room:bath2",
            member="V",
            action="set_cool",
            node="ha/other",
            mode="observe",
            setpoint=28,
            registry=["climate", "virtual", "ac-02"],
            grant_revision=2,
            version=2,
            expires=START + 3600,
        ).items():
            t = self.start(hold=True)
            cmd, error = dispatch(t["plan"] | {field: value}, self.s)
            self.assertIsNone(cmd, field)
            self.assertTrue(error)
            self.count(0)
        for where, field, value in [
            ("site", "online", False),
            ("site", "version", 2),
            ("site", "paused", True),
            ("site", "device_id", "ha/other"),
            ("lock", "paused", True),
            ("permit", "mode", "observe"),
            ("permit", "revision", 2),
            ("permit", "expires", START),
            ("permit", "member", "V"),
            ("permit", "setpoint", 26.0),
            ("permit", "revision", True),
            ("permit", "version", True),
            ("permit", "registry", ("climate", "virtual", "other")),
            ("scenario", "device", "ambiguous"),
            ("scenario", "device", "ir"),
        ]:
            t = self.start(hold=True)
            state = self.s
            (state if where in state else state["site"])[where][field] = value
            self.do("execute")
            self.assertEqual(t["phase"], "blocked", field)
            self.count(0)
        for field, value in (("setpoint", 26.0), ("grant_revision", True), ("version", True)):
            t = self.start(hold=True)
            cmd, error = dispatch(t["plan"] | {field: value}, self.s)
            self.assertIsNone(cmd)
            self.assertTrue(error)
            self.count(0)
        t = self.start("confirm")
        t["phase"] = "ready"  # fabricated planner decision
        self.do("execute")
        self.count(0)

    def test_cancel_takeover_and_pause(self):
        for action in ("cancel", "takeover", "pause", "enter", "offline", "revoke", "swap", "rename"):
            t = self.start()
            self.do(action)
            act(self.s, "start")
            advance(self.s, 3600)
            self.assertIsNone(t["notice"])
            self.assertIsNone(t["device"])
            self.assertIsNotNone(t["ended_at"])
            self.count(1)
            self.do("next")
            act(self.s, "start")
            self.count(0 if action in ("pause", "revoke", "swap") else 1)

    def test_expiry_unknown_and_notice_once(self):
        for profile in ("ir_only", "temperature_only", "silent", "cold", "wrong"):
            t = self.start(response=profile)
            for _ in range(3):
                advance(self.s, 7200)
                self.do("start")
            self.count(1)
            self.assertEqual(t["phase"], "mismatch" if profile == "wrong" else "timeout")
            self.assertEqual(t["device"] is not None, profile in ("cold", "wrong"))
            self.assertEqual(t["gateway"] is not None, profile in ("cold", "ir_only", "wrong"))
            if profile == "temperature_only":
                self.assertTrue(t["ambient"]["reached"])
                self.assertIn("设备响应未知", t["reason"])
            if profile == "cold":
                self.assertIn("设备已响应，室温未达标", t["reason"])
            notices = [e for e in t["events"] if e["kind"] == "notice"]
            self.assertEqual(len(notices), int(profile in ("silent", "cold", "ir_only")))
            if t["notice"]:
                self.assertFalse(t["notice"]["delivered"])
        t = self.start(minutes=1)
        advance(self.s, 3600)
        self.assertEqual(t["phase"], "timeout")
        self.assertFalse(t["ambient"]["reached"])

    def test_reject_spoofed_or_precommand_responses(self):
        t = self.start(response="manual")
        advance(self.s, 2)
        event = {
            "action_id": t["command"]["action_id"],
            "node": AC,
            "home": "lab",
            "version": 1,
            "observed_at": START + 1,
            "kind": "device",
            "registry": ("climate", "virtual", "ac-01"),
            "source": "climate_report",
            "mode": "heat",
            "setpoint": 26,
        }
        for field, bad in [
            ("observed_at", START),
            ("observed_at", START + 5),
            ("observed_at", None),
            ("source", "gateway"),
            ("baseline", True),
            ("assumed", True),
            ("node", "ha/x"),
            ("version", 9),
            ("action_id", "other"),
            ("registry", ["bad"]),
            ("setpoint", None),
            ("mode", None),
        ]:
            self.assertFalse(receive(self.s, event | {field: bad}), field)
        self.assertIsNone(t["device"])
        self.do("level")
        self.assertEqual(t["gateway"]["result"], "output_level_only")
        self.do("meter", value=26)
        self.assertEqual(t["phase"], "tracking")
        self.assertTrue(receive(self.s, event))
        self.assertEqual(t["phase"], "done")
        self.assertFalse(receive(self.s, event))
        self.count(1)

    def test_late_device_not_enough_after_stale_ambient(self):
        t = self.start(response="manual")
        self.do("meter", value=26)
        advance(self.s, 122)
        self.do("report")
        self.assertFalse(inspect(self.s["site"], self.s["now"]).temperature.valid)
        self.assertEqual(t["phase"], "tracking")
        advance(self.s, 900)
        self.assertIn("室温结果未知", t["reason"])

    def test_manual_report_mismatch_off(self):
        t = self.start(response="manual")
        self.do("report")
        self.do("wrong")
        self.assertEqual(t["phase"], "mismatch")
        self.count(1)

    def test_restart_never_replays(self):
        for arg in (dict(hold=True), dict(permission="confirm"), dict()):
            t = self.start(**arg)
            before = deepcopy(t["command"])
            self.s = json.loads(json.dumps(self.s))
            self.assertTrue(interrupt(self.s))
            self.assertFalse(interrupt(self.s))
            act(self.s, "start")
            self.assertEqual(self.s["task"]["phase"], "interrupted")
            self.assertEqual(json.loads(json.dumps(before)), self.s["task"]["command"])
            self.count(int(bool(before)))

    def test_input_constraints(self):
        s = new_state()
        for data in (
            dict(member="A"),
            dict(permission="admin"),
            dict(minutes=True),
            dict(temperature=False),
            dict(lower=27),
            dict(upper=25),
            dict(service="ha"),
            dict(paused=1),
            dict(hold="false"),
        ):
            with self.assertRaises(ValueError):
                act(s, "configure", data)
        self.start()
        with self.assertRaises(ValueError):
            act(self.s, "configure", {"permission": "observe"})
        self.assertTrue(view(self.s)["active"])
