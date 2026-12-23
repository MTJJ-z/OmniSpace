import copy
import json
import unittest
from dataclasses import replace

from omni.world import (
    LIVING,
    MASTER,
    Binding,
    Edge,
    Graph,
    Node,
    Sample,
    project,
    residence,
    seed,
    with_devices,
)


class WorldTests(unittest.TestCase):
    def setUp(self):
        self.key = "ha/thermometer"
        self.b = Binding(
            self.key,
            "temperature",
            "sensor.room",
            "test",
            "probe01",
            "thermistor",
            target=MASTER,
            unit="°C",
        )
        self.sample = Sample("p1", "lab", 1, self.b.entity, self.b.registry, 22, 15, 16, 17, 15, "°C")
        self.g = with_devices(residence(), 1, {self.key: ("探头", MASTER)}, (self.b,))

    def read(self, *rows, t=20):
        return self.g.fact(rows, MASTER, "temperature", t)

    def test_uses_validated_mercado_anchors(self):
        model = seed()
        before = copy.deepcopy(model)
        graph = project("test", 5, model)
        self.assertEqual(graph.node("furniture:living-table").parent, LIVING)
        self.assertIn("room:bath2", graph.related(MASTER, "connected"))
        self.assertFalse(graph.targets(LIVING, "turn_on"))
        self.assertEqual(len([n for n in graph.nodes if n.kind == "item"]), 24)
        self.assertEqual(before, model)
        self.assertEqual(Graph.restore(json.loads(json.dumps(self.g.as_dict()))), self.g)

    def test_ambiguous_counts_offline_targets(self):
        model = seed()
        bikes = ["one", "two"]
        model["placements"] = [
            {"device_id": k, "on_item_id": "furniture:living-table", "offset_xz": [0, 0]} for k in bikes
        ]
        inventory = {"ha/" + k: ("台灯", LIVING) for k in bikes}
        bindings = [
            Binding(
                "ha/" + k, "light", "light." + k, "mqtt", k, k, actions=("turn_on",), online=k == "one"
            )
            for k in bikes
        ]
        graph = project("lab", 1, model, bindings, devices=inventory)
        self.assertEqual(len(graph.targets(LIVING, "turn_on", "furniture:living-table")), 2)
        model["placements"].pop(0)
        g2 = project("lab", 2, model, bindings, devices=inventory)
        self.assertEqual(g2.targets(LIVING, "turn_on", "furniture:living-table"), (bindings[1],))
        self.assertFalse(g2.targets(MASTER, "turn_on"))

    def test_separate_clocks_scope_and_identity(self):
        for delta in (
            dict(occurred_at=21),
            dict(received_at=21),
            dict(available_at=21),
            dict(observed_at=21),
            dict(available_at=None),
            dict(home="elsewhere"),
            dict(registry=("sensor", "test", "new")),
            dict(version=2),
        ):
            with self.subTest(delta=delta):
                self.assertEqual(self.read(replace(self.sample, **delta)).validity, "missing")
        self.assertEqual(self.read(self.sample, t=135).value, 22)
        self.assertEqual(self.read(self.sample, t=136).validity, "stale")
        self.assertEqual(self.read(replace(self.sample, observed_at=None)).validity, "unsampled")
        self.assertEqual(self.read(replace(self.sample, quality="assumed")).validity, "assumed")

    def test_invalid_does_not_fall_back_to_older_reading(self):
        s = self.sample
        for value in ("unavailable", "unknown", "inf", None, float("nan"), True):
            new = replace(s, event_id="p2", observed_at=16, value=value)
            self.assertIsNone(self.read(new, s).value)
        self.assertEqual(self.read(replace(s, value=71.6, unit="°F")).value, 22)
        self.assertEqual(self.read(s, replace(s, value=24)).validity, "conflict")

    def test_lineage_not_an_extra_vote(self):
        copy_binding = replace(self.b, entity="sensor.panel", uid="alias", derived=True)
        other = replace(self.b, entity="sensor.other", uid="two", lineage="independent")
        self.g = replace(self.g, bindings=(self.b, copy_binding, other))
        second = replace(self.sample, registry=copy_binding.registry, entity=copy_binding.entity)
        third = replace(self.sample, registry=other.registry, entity=other.entity, value=23)
        self.assertEqual(self.read(second).validity, "assumed")
        reading = self.read(self.sample, second, third)
        self.assertEqual(reading.validity, "conflict")
        self.assertTrue(any(e["duplicate"] for e in reading.evidence))
        self.assertEqual(self.read(self.sample, second).value, 22)

    def test_rejects_unstable_shapes(self):
        with self.assertRaises(ValueError):
            replace(self.g, nodes=self.g.nodes + (Node("x", "item", "环", "x"),))
        with self.assertRaises(ValueError):
            replace(self.g, bindings=(self.b, replace(self.b, entity="sensor.renamed")))
        with self.assertRaises(ValueError):
            replace(self.g, edges=(Edge("bad", "on", MASTER),))
        self.g = replace(self.g, bindings=(replace(self.b, verified=False),))
        self.assertEqual(self.read(self.sample).validity, "unverified")
