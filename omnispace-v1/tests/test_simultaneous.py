"""Transport order is not a tie-breaker for what a device measured."""

import itertools
import unittest
from dataclasses import replace

from omni import simulation
from omni.bedroom import MASTER, Scenario, house, inspect, reading
from omni.h07 import HEATER, START, sample
from omni.world import Sample
from tests.test_capture import HEAT, Harness


class Simultaneous(Harness):
    def test_delayed_contradiction_preserves_the_checkpoint(self):
        writer = self.collect()
        writer.bind(self.g, START - 5)
        a = sample(self.g, HEAT, True, START, event="a")
        writer.ingest(a)
        writer.freeze("night", "at-first", START, "play", {"quiet": "eligible"}, "quiet")
        self.now += 2
        writer.ingest(sample(self.g, HEAT, False, START, event="b", late=1))
        writer.freeze("night", "contested", self.now, "play")
        reader = self.read()
        self.assertIs(reader.live(START).fact(HEATER, "heating").value, True)
        earlier = reader.decision("at-first", self.now)
        self.assertIs(earlier["facts"][HEATER + "/heating"]["value"], True)
        self.assertEqual(reader.live(self.now).fact(HEATER, "heating").validity, "conflict")
        self.assertIsNone(reader.decision("contested", self.now)["facts"][HEATER + "/heating"]["value"])
        state = self.read("state")
        label = state.sample("contested", self.now, obj=HEATER, feature="heating", typical=True)[
            "label"
        ]
        self.assertEqual(label, {"value": None, "reason": "conflict"})
        writer.ingest(sample(self.g, HEAT, False, self.now, event="c"))
        self.assertIs(reader.live(self.now).fact(HEATER, "heating").value, False)
        self.assertEqual(
            reader.decision("contested", self.now)["facts"][HEATER + "/heating"]["validity"], "conflict"
        )

    def test_physical_sample_time_is_shared_even_if_ha_times_differ(self):
        a = sample(self.g, HEAT, True, START, event="a")
        b = replace(sample(self.g, HEAT, False, START + 1, event="b"), observed_at=START)
        older = sample(self.g, HEAT, False, START - 1, event="old", late=4)
        for order in itertools.permutations([a, b, older]):
            view = self.g.fact(order, HEATER, "heating", START + 3)
            self.assertEqual(view.validity, "conflict")
            self.assertEqual([e["event_id"] for e in view.evidence], ["a", "b"])
        for invalid in ("unknown", "unavailable", None, "not-a-switch"):
            self.assertFalse(
                self.g.fact([a, replace(b, value=invalid)], HEATER, "heating", START + 3).valid
            )

    def test_equivalent_units_do_not_create_votes_or_a_conflict(self):
        s = simulation.new_state()
        sensor = Sample(**s["site"]["samples"][0])
        graph = house(s["site"])
        late = replace(
            sensor,
            unit="°F",
            value=71.6,
            event_id="alt",
            received_at=s["now"] + 3,
            available_at=s["now"] + 4,
        )
        for rows in ((sensor, late), (late, sensor)):
            f = graph.fact(rows, MASTER, "temperature", s["now"] + 5)
            self.assertEqual((f.validity, f.value, f.unit), ("valid", 22.0, "°C"))
            self.assertEqual([r["duplicate"] for r in f.evidence], [False, True])

    def test_conflicting_presence_cannot_clear_an_execution_gate(self):
        state = simulation.new_state(Scenario(permission="auto", hold=True))
        simulation.act(state, "start")
        t = state["task"]
        self.assertEqual(t["phase"], "ready")
        site = state["site"]
        graph = house(site)
        when = state["now"] + 1
        first = reading(graph, "binary_sensor.master_presence", True, when, event_id="on")
        second = reading(graph, "binary_sensor.master_presence", False, when, event_id="off")
        second.update(received_at=when + 1, available_at=when + 1)
        site["samples"].extend([first, second])
        simulation.advance(state, 2)
        simulation.act(state, "execute", {"task": t["id"]})
        self.assertEqual(t["phase"], "blocked")
        self.assertEqual(inspect(site, state["now"]).occupied.validity, "conflict")
        self.assertIsNone(t["command"])
        self.assertEqual(state["lock"]["sent"], [])

    def test_interactive_review_preserves_both_sides(self):
        for mode, final in (("confirm", "confirm"), ("auto", "execute")):
            state = simulation.new_state(Scenario(permission=mode, hold=mode == "auto"))
            simulation.act(state, "start")
            task = state["task"]
            ctx = {"task": task["id"]}
            deadline = task["deadline"]
            simulation.act(state, "disagree", ctx)
            self.assertEqual(task["deadline"], deadline)
            facts = simulation.view(state)["evidence"]["occupied"]
            self.assertEqual(facts["validity"], "conflict")
            first, last = facts["evidence"]
            self.assertEqual(first["observed_at"], last["observed_at"])
            self.assertEqual(first["received_at"] + 1, last["received_at"])
            self.assertEqual([first["value"], last["value"]], [True, False])
            simulation.act(state, final, ctx | ({"member": "U"} if mode == "confirm" else {}))
            self.assertEqual(task["phase"], "blocked")
            check = next(e for e in task["events"] if e["kind"] == "check")
            self.assertEqual(check["snapshot"]["occupied"]["validity"], "conflict")
            self.assertIsNone(task["command"])
            self.assertIn("冲突", task["reason"])
            simulation.act(state, "start")
            self.assertEqual(state["lock"]["sent"], [])

    def test_new_measurement_within_the_original_window(self):
        state = simulation.new_state(Scenario(permission="confirm"))
        simulation.act(state, "start")
        task = state["task"]
        ctx = {"task": task["id"]}
        simulation.act(state, "disagree", ctx)
        simulation.act(state, "leave", ctx)
        self.assertIs(simulation.view(state)["evidence"]["occupied"]["value"], False)
        simulation.act(state, "confirm", ctx | {"member": "U"})
        self.assertEqual(state["lock"]["sent"], [ctx["task"]])
        self.assertEqual(sum(e["kind"] == "ask" for e in task["events"]), 1)
        with self.assertRaises(ValueError):
            simulation.act(state, "disagree", ctx)
        check = next(e for e in task["events"] if e["kind"] == "check")
        self.assertEqual(check["snapshot"]["occupied"]["validity"], "valid")
        snapshots = [e["snapshot"]["occupied"] for e in task["events"] if e.get("snapshot")]
        self.assertIn("conflict", [r["validity"] for r in snapshots])

    def test_deadline_cannot_be_extended_by_injecting_reports(self):
        for n in (58, 59):
            state = simulation.new_state(Scenario(permission="confirm"))
            simulation.act(state, "start")
            task = state["task"]
            ctx = {"task": task["id"]}
            simulation.advance(state, n)
            with self.assertRaises(ValueError):
                simulation.act(state, "disagree", ctx | {"value": False})
            simulation.act(state, "disagree", ctx)
            self.assertEqual(task["phase"], "expired")
            self.assertEqual(task["ended_at"], task["deadline"])
            self.assertIsNone(task["command"])


if __name__ == "__main__":
    unittest.main()
