import json
import unittest

from omni import inspect_world, object_view, simulation, watching
from omni.bedroom import AC, THERM, Scenario
from omni.h07 import HEATER
from omni.world import MASTER, Graph


def slot(rows, name):
    return next(f for f in rows if f["feature_key"] == name)


class ObjectViewTests(unittest.TestCase):
    def test_stateless_cli_and_furniture_have_no_control(self):
        table = inspect_world.query("furniture:living-table")
        self.assertEqual(table["object"]["parent"], "room:living")
        self.assertFalse(table["bindings"])
        self.assertFalse(table["observations"])
        self.assertIn("in", {r["relation"] for r in table["relations"]})
        with self.assertRaises(ValueError):
            inspect_world.query(MASTER, scene="bedroom", offset=200)
        with self.assertRaises(StopIteration):
            inspect_world.query("ha/missing")

    def test_targets_and_sources_share_exactly_the_same_fact(self):
        room = simulation.new_state(Scenario(quality="conflict"))
        data = object_view.bedroom(room)
        obj = object_view.select(data, MASTER)
        thermometer = object_view.select(data, THERM)
        fact = slot(obj["observations"], "temperature")
        self.assertEqual(fact, slot(thermometer["observations"], "temperature"))
        self.assertEqual(fact["validity"], "conflict")
        self.assertEqual(len(fact["sources"]), 2)
        self.assertEqual(len(thermometer["bindings"]), 1)
        self.assertIsNone(fact["value"])
        self.assertEqual(Graph.restore(data).home, "lab")
        self.assertNotIn("permission", data)

    def test_command_is_not_a_measured_setpoint(self):
        s = simulation.new_state(Scenario(permission="auto", response="manual"))
        simulation.act(s, "start")
        task = {"task": s["task"]["id"]}

        def read():
            return object_view.select(object_view.bedroom(s), AC)["observations"]

        self.assertIsNone(slot(read(), "setpoint")["value"])
        simulation.act(s, "ir", task)
        self.assertIsNone(slot(read(), "setpoint")["value"])
        simulation.act(s, "report", task)
        actual = slot(read(), "setpoint")
        self.assertEqual(actual["value"], 26)
        self.assertFalse(actual["evidence"][0]["baseline"])
        simulation.advance(s, 121)
        self.assertEqual(slot(read(), "setpoint")["validity"], "stale")

    def test_rename_and_address_reuse_are_inferred_from_identity(self):
        for action, kind in (("rename", "rename"), ("swap", "replacement")):
            room = simulation.new_state(Scenario(permission="confirm"))
            simulation.act(room, "start")
            simulation.act(room, action, {"task": room["task"]["id"]})
            data = object_view.bedroom(json.loads(json.dumps(room)))
            (comparison,) = data["changes"]
            self.assertEqual(comparison["kind"], kind)
            a, b = comparison["before"], comparison["after"]
            self.assertEqual(a["registry"] == b["registry"], kind == "rename")
            self.assertEqual(a["node"] == b["node"], kind == "rename")
            self.assertEqual(a["entity"] == b["entity"], kind == "replacement")
            self.assertEqual(slot(data["observations"], "mode")["validity"], "missing")
            self.assertEqual(comparison["version"], data["version"])

    def test_view_cannot_surface_later_bindings_or_personal_memory(self):
        s = watching.new_state()
        initial = object_view.replay(s)
        watching.act(s, "seek", dict(day=0, offset=600))
        watching.act(s, "save", dict(value="quiet", explicit=True))
        watching.act(s, "replace", {})
        after = object_view.replay(s)
        self.assertEqual(after["version"], 2)
        self.assertEqual(len(after["changes"]), 1)
        self.assertNotIn("quiet", json.dumps(after))
        self.assertEqual(after["changes"][0]["at"], initial["at"] + 600)
        self.assertEqual(slot(after["observations"], "heating")["validity"], "missing")
        watching.act(s, "seek", dict(day=0, offset=0))
        self.assertEqual(initial, object_view.replay(s))
        query = inspect_world.query(HEATER, scene="replay", offset=599, replaced_at=600)
        self.assertEqual(query, inspect_world.query(HEATER, scene="replay", offset=599))
        self.assertNotIn("unit-2", json.dumps(query))

    def test_same_lineage_channels_are_related_not_independent(self):
        data = object_view.replay(watching.new_state())
        fact = slot(data["observations"], "heating")
        (i,) = fact["channels"]
        links = data["channels"][i]["related"]
        self.assertEqual(
            {data["bindings"][j]["entity"] for j in links},
            {"sensor.bath_power", "binary_sensor.bath_panel"},
        )
        for j in links:
            self.assertIn(i, data["channels"][j]["related"])
        self.assertEqual(slot(data["observations"], "light")["validity"], "assumed")
        independent = object_view.select(data, "ha/meter")
        self.assertEqual(independent["observations"][0]["value"], 1170)
        self.assertFalse(independent["changes"])

    def test_version_cache_does_not_mix_sessions_or_activations(self):
        a = watching.new_state()
        b = watching.new_state()
        original = object_view.replay(a)
        for step in range(1, 99):
            watching.act(a, "seek", {"day": 0, "offset": step})
            watching.act(a, "replace", {})
        full = object_view.replay(a)
        self.assertEqual(full["version"], 99)
        self.assertEqual(len(full["changes"]), 98)
        self.assertEqual(full["changes"][0]["before"]["node"], "ha/bath-unit-1")
        self.assertEqual(full["changes"][-1]["after"]["node"], "ha/bath-unit-99")
        with self.assertRaises(ValueError):
            watching.act(a, "replace", {})
        self.assertEqual(original, object_view.replay(b))
        full["nodes"][0]["name"] = "ignored"
        self.assertNotEqual(full, object_view.replay(a))
        watching.act(a, "seek", dict(day=0, offset=0))
        self.assertEqual(original, object_view.replay(a))
