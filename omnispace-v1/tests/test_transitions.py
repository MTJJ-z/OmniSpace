"""A binding change is a point in the local replay, not an edit to every past frame."""

import unittest

from omni import rare_panel, watching, week
from omni.h07 import HEATER
from omni.series import NAMES, OFFSETS


class ReplacementTests(unittest.TestCase):
    def setUp(self):
        self.s = watching.new_state()

    def act(self, action, **data):
        watching.act(self.s, action, data)

    def jump(self, day, t=0):
        self.act("seek", day=day, offset=t)
        return watching.view(self.s)

    def graph(self):
        return week.snapshot(self.s, self.s["day"], self.s["now"]).graph

    def test_rewind_before_replacement_restores_every_old_visible_field(self):
        original = self.jump(2)
        old_heater = self.graph().lookup("switch.bath_heat")
        tv = self.graph().lookup("media_player.tv")
        inputs = week.inputs(self.s, 2, 0)
        self.jump(2, 600)
        self.act("replace")
        after = self.jump(2, 600)
        new_heater = self.graph().lookup("switch.bath_heat")
        self.assertEqual(old_heater.entity, new_heater.entity)
        self.assertNotEqual(old_heater.registry, new_heater.registry)
        self.assertNotEqual(old_heater.node, new_heater.node)
        self.assertNotEqual(old_heater.lineage, new_heater.lineage)
        self.assertEqual(self.graph().lookup("media_player.tv"), tv)
        self.assertEqual(new_heater.slot, (HEATER, "heating"))
        self.assertEqual(self.graph().node(HEATER).kind, "appliance")
        self.assertEqual(after["opening"], original["opening"])
        self.assertEqual(week.inputs(self.s, 2, 0), inputs)
        self.assertEqual(original, self.jump(2))
        self.assertEqual(old_heater, self.graph().lookup("switch.bath_heat"))
        self.assertEqual(self.jump(2, 599)["clock"]["version"], 1)
        self.assertEqual(self.jump(2, 600), after)
        self.assertEqual(self.jump(3, 0)["clock"]["version"], 2)

    def test_old_sources_and_intervention_may_not_leak_across_switch(self):
        self.jump(4, 5)
        self.act("edit", water="on", heating="off", vent="off", exception=True)
        self.jump(4, 10)
        self.act("replace")
        data = self.jump(4, 100)
        self.assertEqual(data["observed"]["water"], True)
        self.assertFalse(data["settings"]["exception"])
        for key in ("heating", "vent", "meter", "drying"):
            self.assertIsNone(data["facts"][key]["value"])
        self.assertEqual(data["actual"]["action"], "fork")
        self.assertEqual([e["kind"] for e in data["events"]], ["play", "edit", "edit", "replace"])
        self.assertEqual(data["branches"], ["quiet"])
        self.act("edit", heating="on", drying="off", water="off")
        self.act("request")
        self.assertNotIn("heat_only", self.jump(4, 105)["branches"])
        self.act("edit", shared=False)
        self.act("request")
        self.assertIn("heat_only", self.jump(4, 106)["branches"])
        self.act("edit", shared=None)
        self.act("request")
        self.assertNotIn("heat_only", self.jump(4, 107)["branches"])
        self.act("restore")
        current = self.jump(4, 110)
        self.assertIsNone(current["observed"]["heating"])
        self.assertEqual(current["clock"]["version"], 2)
        self.assertEqual(current["events"][-1]["kind"], "replace")

    def test_prior_request_is_visible_only_on_its_original_version(self):
        self.act("request")
        self.jump(0, 5)
        self.act("replace")
        self.assertIn("heat_only", self.jump(0, 4)["branches"])
        self.assertNotIn("heat_only", self.jump(0, 5)["branches"])
        self.assertIsNone(self.jump(0, 6)["control"]["request"])
        self.assertIsNone(self.jump(0, 6)["observed"]["heating"])
        self.jump(0, 1)
        with self.assertRaises(ValueError):
            self.act("replace")

    def test_no_retroactive_effect_on_study_and_no_mixed_trajectory(self):
        self.jump(3, 0)
        original = rare_panel.view({"replay": self.s})["current"]
        self.jump(3, 360)
        self.act("replace")
        self.act("edit", heating="on", drying="off", vent="on")
        self.jump(3, 365)
        x = week.inputs(self.s, 3, 365)
        cut_times = [None] * (len(x) - len(OFFSETS)) + [365 + offset for offset in OFFSETS]
        for at, step in zip(cut_times, x, strict=True):
            if at is None or at < 360:
                for key in ("heating", "vent", "drying", "power"):
                    self.assertEqual(step[NAMES.index(key)], [0.0] * 4)
        self.assertEqual(x[-1][NAMES.index("heating")][1], 1)
        self.jump(3)
        self.assertEqual(rare_panel.view({"replay": self.s})["current"], original)

    def test_replaced_at_start_missing_is_not_off_or_a_scripted_shutdown(self):
        self.act("replace")
        data = self.jump(0, 2000)
        self.assertIsNone(data["actual"]["on"])
        self.assertFalse(data["actual"]["self"])
        self.assertEqual(data["diary"]["known"], 0)
        self.assertEqual([e["kind"] for e in data["events"]], ["replace"])
        self.assertIsNone(data["observed"]["heating"])
        self.assertIsNone(data["facts"]["meter"]["value"])
        self.assertIs(self.jump(1)["observed"]["heating"], True)

    def test_memory_and_earlier_exceptions_are_scoped_to_unit_and_member(self):
        self.jump(0, 15)
        self.act("save", value="quiet", explicit=True)
        self.act("cancel")
        self.act("bookmark")
        original = self.jump(0, 18)
        self.jump(0, 20)
        self.act("replace")
        after = self.jump(0, 20)
        self.assertFalse(after["memory"]["preference"])
        self.assertFalse(after["settings"]["exception"])
        self.assertFalse(after["saved"])
        self.assertIn("当次不打扰", str(after["events"]))
        self.act("focus", member="V")
        self.assertNotIn("当次不打扰", str(self.jump(0, 30)["events"]))
        self.assertFalse(self.jump(0, 15)["settings"]["exception"])
        self.act("focus", member="U")
        self.assertEqual(self.jump(0, 18), original)
        self.jump(0, 30)
        self.act("edit", heating="on")
        self.act("restore")
        self.assertEqual(self.jump(0, 18), original)
        self.jump(0, 40)
        self.act("forget")
        gone = self.jump(0, 18)
        self.assertFalse(gone["saved"])
        self.assertFalse(gone["memory"]["preference"])
        self.assertNotIn("当次不打扰", str(gone["events"]))

    def test_old_meter_and_panel_cannot_reappear_at_pre_binding_time(self):
        self.jump(0, 320)
        self.act("replace")
        self.act("edit", heating="stale")
        hidden = self.jump(0, 321)
        self.assertEqual(hidden["facts"]["heating"]["validity"], "missing")
        self.assertFalse(hidden["facts"]["meter"]["evidence"])
        self.assertEqual(self.jump(0, 550)["facts"]["heating"]["validity"], "stale")
        self.act("replace")
        self.assertEqual(self.jump(0, 555)["clock"]["version"], 3)
        self.assertEqual(self.jump(0, 530)["clock"]["version"], 2)
        self.assertEqual(self.jump(0, 300)["clock"]["version"], 1)
        self.assertIsNone(self.jump(0, 556)["observed"]["heating"])

    def test_revisit_fresh_nights_after_replacement_allows_new_history(self):
        self.jump(0, 339)
        self.act("replace")
        past = week.inputs(self.s, 2, 0)
        first, second = past[-len(OFFSETS) - 2 : -len(OFFSETS)]
        self.assertEqual(first[NAMES.index("heating")], [0.0] * 4)
        self.assertEqual(second[NAMES.index("heating")][1], 1)
        self.assertEqual(first[NAMES.index("playing")][1], 1)

    def test_older_saved_replay_without_a_timeline_is_still_readable(self):
        self.s.pop("replacements")
        self.s["version"] = 3
        self.assertEqual(self.jump(5)["clock"]["version"], 3)
        self.assertEqual(self.jump(5)["history"]["n"], 0)
        self.act("replace")
        self.assertEqual(self.jump(4)["clock"]["version"], 3)
        self.assertEqual(self.jump(5)["clock"]["version"], 4)
        self.assertEqual(self.jump(4)["history"]["n"], 0)
