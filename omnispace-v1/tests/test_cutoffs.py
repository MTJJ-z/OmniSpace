"""Timing and binding boundaries below one second in the isolated event journal."""

import math
import unittest
from dataclasses import replace

from omni.h07 import HEATER, START, sample
from omni.ingress import Ingress
from tests.test_capture import HEAT, Harness


class FractionalCutoffs(Harness):
    def test_adjacent_states_and_exact_publication(self):
        w = self.collect(replace(self.grant, origin="isolated_ha"))
        w.bind(self.g, START - 30)
        port = Ingress(w)
        port.baseline([])
        r = self.read()

        def add(name, t, on):
            self.now = START + t
            observed = self.now - 0.03
            received = self.now - 0.01
            args = dict(
                registry=self.g.lookup(HEAT).registry,
                version=1,
                event_id=name,
                observed_at=observed,
                occurred_at=self.now - 0.02,
                received_at=received,
                available_at=self.now,
            )
            data = {"entity_id": HEAT, "state": "on" if on else "off"}
            self.assertEqual(port.push(data, **args), 1)
            self.assertEqual(port.drain(), 1)
            self.assertEqual(port.push(data, **args), 1)
            self.assertEqual(port.drain(), 0)
            return self.now

        a = add("on-a", 0.125, True)
        mark = w.freeze("bath", "visible", a, "test")
        b = add("off-b", 0.875, False)
        self.assertEqual(r.live(math.nextafter(a, -math.inf)).samples, ())
        self.assertIs(r.live(a).fact(HEATER, "heating").value, True)
        self.assertIs(r.live(math.nextafter(b, -math.inf)).fact(HEATER, "heating").value, True)
        self.assertIs(r.live(b).fact(HEATER, "heating").value, False)
        self.assertEqual(r.evidence(b)[-1]["previous"], dict(event_id="on-a", value=True))
        self.assertEqual(r.evidence(b)[0]["sample"]["available_at"], a)
        cut = r.decision("visible", b)
        self.assertEqual(cut["mark"], mark)
        self.assertTrue(cut["facts"][HEATER + "/heating"]["value"])
        with self.assertRaises(ValueError):
            r.live(math.nextafter(b, math.inf))

    def test_late_backfill_and_new_binding_in_the_same_second(self):
        w = self.collect()
        w.bind(self.g, START)
        self.now += 0.2
        w.freeze("bath", "D", self.now, "test")
        self.now = START + 0.3
        late = sample(self.g, HEAT, True, START + 0.1)
        w.ingest(replace(late, received_at=self.now, available_at=self.now))
        r = self.read()
        self.assertIsNone(r.decision("D", self.now)["facts"][HEATER + "/heating"]["value"])
        self.assertTrue(r.live(self.now).fact(HEATER, "heating").value)
        self.now = START + 0.6
        w.bind(replace(self.g, version=2), START + 0.4, received=START + 0.5, visible=self.now)
        self.assertEqual(r.live(START + 0.59).graph.version, 1)
        self.assertEqual(r.live(self.now).graph.version, 2)
        self.assertFalse(r.live(self.now).fact(HEATER, "heating").valid)
        new = replace(
            late,
            version=2,
            event_id="late2",
            occurred_at=self.now,
            received_at=self.now,
            available_at=self.now,
        )
        with self.assertRaises(PermissionError):
            w.ingest(new)
        w.ingest(replace(new, observed_at=self.now))
        self.now = START + 0.8
        w.gap("disconnect", START + 0.65, self.now)
        self.assertEqual(r.live(self.now).fact(HEATER, "heating").validity, "gap")

    def test_live_checkpoint_is_not_a_caller_backdate(self):
        instant = START + 0.01

        def next_time():
            nonlocal instant
            instant += 0.0001
            return instant

        w = self.collect()
        w.bind(self.g, START)
        w.clock = next_time
        when, seq = w.checkpoint("session", "cut", "telemetry")
        self.assertLess(when, instant)
        self.now = START + 1
        d = self.read().decision("cut", self.now)
        self.assertEqual((d["at"], d["mark"], d["branch"]), (when, seq, "not_run"))
        with self.assertRaises(ValueError):
            w.freeze("session", "late", when, "telemetry")

    def test_invalid_cutoffs_and_durations(self):
        w = self.collect()
        w.bind(self.g, START)
        r = self.read()
        for bad in (True, False, -1, float("inf"), float("nan"), "1.2", None, 2**50):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                r.live(bad)
        with self.assertRaises(ValueError):
            replace(self.grant, start=START - 0.5)


if __name__ == "__main__":
    unittest.main()
