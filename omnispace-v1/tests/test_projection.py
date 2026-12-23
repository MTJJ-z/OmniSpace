"""The UI projection and the allowlisted reader must agree on the same cut."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from omni import h07, watching, week
from omni.journal import Collector, restrict
from omni.replay import Replay
from omni.world import BATH, LIVING, MASTER, normalize

HEAT = "switch.bath_heat"
UNIT = "ha/bath-unit-1"


class ScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "timeline.db"
        self.graph = week.space(1)
        self.epoch = week.start(0)
        self.grant = replace(h07.consent(self.graph), start=self.epoch - 3600)
        self.now = self.epoch
        self.writer = Collector(self.path, self.grant, lambda: self.now)
        self.addCleanup(self.writer.close)

    def test_channels_survive_authorized_semantic_targets_not_nearby_rooms(self):
        graph = self.graph
        active = restrict(graph, self.grant)
        self.assertEqual(len(active.bindings), len(graph.bindings))
        self.assertEqual(active.lookup(HEAT).slot, (h07.HEATER, "heating"))
        self.assertEqual(active.node(h07.HEATER).name, h07.HEATER)
        self.assertTrue(all(not b.actions and not b.verifies for b in active.bindings))
        living = restrict(graph, replace(self.grant, rooms=(LIVING,)))
        self.assertIsNone(living.lookup(HEAT))
        self.assertNotIn(h07.HEATER, {n.id for n in living.nodes})
        self.assertIn(h07.TV, {n.id for n in living.nodes})
        narrow = replace(self.grant, rooms=(BATH,), channels=((HEAT, "state"),))
        selected = restrict(graph, narrow)
        self.assertEqual(len(selected.bindings), 1)
        self.assertEqual(selected.lookup(HEAT).node, UNIT)
        self.assertNotIn(h07.TV, {n.id for n in selected.nodes})
        self.assertNotIn("ha/meter", {n.id for n in selected.nodes})
        for target in (MASTER, "furniture:living-table", h07.TV):
            channels = tuple(
                replace(b, target=target) if b.entity == HEAT else b for b in graph.bindings
            )
            with self.assertRaises(ValueError):
                restrict(replace(graph, bindings=channels), narrow)

    def test_freeze_and_replay_after_replacement_keep_per_cut_sources(self):
        w = self.writer
        unit = self.graph.lookup(HEAT)
        s = watching.new_state()
        w.bind(self.graph, self.epoch - 500)
        snap = week.snapshot(s, 0, 0)
        for row in snap.samples:
            self.assertTrue(w.ingest(row))
            self.assertFalse(w.ingest(row))
        w.freeze("E", "D1", self.epoch, "play", {"quiet": "eligible"}, "quiet", 1)
        self.now += 100
        watching.act(s, "seek", {"day": 0, "offset": 100})
        watching.act(s, "replace", {})
        next_graph = week.space(2)
        w.bind(next_graph, self.now, visible=self.now + 5)
        with self.assertRaises(PermissionError):
            w.ingest(h07.sample(self.graph, HEAT, False, self.now))
        with self.assertRaises(PermissionError):
            w.ingest(replace(h07.sample(next_graph, HEAT, True, self.now), observed_at=self.now - 1))
        watching.act(s, "edit", {"heating": "off"})
        for row in week.snapshot(s, 0, 100).samples:
            self.assertTrue(w.ingest(row))
        self.now += 6
        with Replay(self.path, self.grant.id, "replay", lambda: self.now) as reader:
            old = reader.live(self.epoch)
            current = reader.live(self.now)
            self.assertEqual(reader.live(self.now - 2).graph.version, 1)
            self.assertEqual(current.graph.version, 2)
            before = old.fact(h07.HEATER, "heating")
            after = current.fact(h07.HEATER, "heating")
            self.assertTrue(before.value)
            self.assertIs(after.value, False)
            self.assertEqual(before.evidence[0]["source_ref"], unit.node)
            self.assertNotEqual(after.evidence[0]["source_ref"], unit.node)
            self.assertEqual(old.facts(), reader.decision("D1", self.now)["facts"])
            self.assertEqual(len(old.samples), len(snap.samples))
            self.assertEqual(len(old.mask_heating()), len(snap.mask_heating()))

    def test_versions_clocks_and_registry_have_exact_types(self):
        self.writer.bind(self.graph, self.epoch - 50)
        sample = h07.sample(self.graph, HEAT, True, self.now)
        for v in (True, 1.0):
            with self.subTest(v=v):
                with self.assertRaises(ValueError):
                    replace(self.graph, version=v)
                invalid = replace(sample, version=v)
                self.assertFalse(self.graph.fact([invalid], h07.HEATER, "heating", self.now).valid)
                with self.assertRaises(PermissionError):
                    self.writer.ingest(invalid)
        for key, value in (
            ("registry", None),
            ("registry", True),
            ("registry", "switch"),
            ("baseline", 1),
            ("received_at", True),
            ("observed_at", False),
            ("available_at", float("-inf")),
            ("occurred_at", float("nan")),
        ):
            with self.subTest(key=key, value=value):
                bad = replace(sample, **{key: value})
                self.assertFalse(self.graph.fact([bad], h07.HEATER, "heating", self.now).valid)
                with self.assertRaises((ValueError, PermissionError)):
                    self.writer.ingest(bad)

    def test_binding_flags_and_normalized_output_must_be_well_typed(self):
        heater = self.graph.lookup(HEAT)
        for key, value in (
            ("ttl", True),
            ("ttl", float("nan")),
            ("verified", 1),
            ("online", "false"),
            ("derived", 0),
            ("actions", "set_heat"),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                replace(self.graph, bindings=(replace(heater, **{key: value}),))
        with self.assertRaises(ValueError):
            normalize("power", 1e308, "kW")

    def test_equal_stamp_quality_disagreement_is_not_a_safe_retry(self):
        self.writer.bind(self.graph, self.epoch - 50)
        a = h07.sample(self.graph, "media_player.tv", True, self.now)
        self.writer.ingest(a)
        self.assertFalse(self.writer.ingest(replace(a, quality="assumed")))
        with Replay(self.path, self.grant.id, "replay", lambda: self.now) as reader:
            at = reader.live(self.now)
            self.assertEqual(at.fact(h07.TV, "playing").validity, "gap")
            self.assertEqual(at.gaps[-1]["reason"], "event_collision")

    def test_subscription_echo_of_baseline_cannot_trigger_gap_or_relabel(self):
        self.writer.bind(self.graph, self.epoch - 50)
        baseline = h07.sample(self.graph, "media_player.tv", True, self.now, baseline=True)
        self.writer.ingest(baseline)
        self.assertFalse(self.writer.ingest(replace(baseline, baseline=False)))
        with Replay(self.path, self.grant.id, "replay", lambda: self.now) as reader:
            at = reader.live(self.now)
            self.assertEqual(len(at.samples), 1)
            self.assertTrue(at.samples[0].baseline)
            self.assertFalse(at.gaps)
            self.assertTrue(at.fact(h07.TV, "playing").valid)
