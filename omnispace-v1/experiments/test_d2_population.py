"""Data and counterfactual separation on pilot seeds only."""

import unittest
from dataclasses import replace

import numpy as np

from experiments.d2 import population as pop
from omni import d2


class Population(unittest.TestCase):
    def setUp(self):
        self.design = pop.Design(pop.PILOT[0], True)
        self.p, self.o, self.t = pop.generate(self.design, "train")

    def test_disjoint_home_and_time(self):
        seen = {}
        periods = []
        for part in pop.PARTS:
            p, o, t = pop.generate(self.design, part)
            pop.check_panel(p, self.design, part)
            pop.check_log(p, o)
            pop.check_oracle(o, t)
            seen[part] = set(p.home)
            periods.append((p.day.min(), p.day.max()))
        for i, left in enumerate(pop.PARTS):
            for right in pop.PARTS[i + 1 :]:
                if left == "train" and right.endswith("_time"):
                    self.assertLess(seen[right], seen[left])
                else:
                    self.assertFalse(seen[left] & seen[right])
        self.assertLess(periods[0][1] + 3, periods[1][0])
        self.assertLess(periods[1][1] + 3, periods[2][0])
        self.assertLess(periods[3][1] + 3, periods[4][0])
        with self.assertRaises(ValueError):
            pop.Design(pop.PILOT[0], False)
        with self.assertRaises(ValueError):
            pop.check_panel(self.p, self.design, "test_time")

    def test_single_logged_branch_and_independent_storage(self):
        p, o, t = self.p, self.o, self.t
        self.assertFalse(set(p.export()) & set(o.export()))
        self.assertFalse(np.shares_memory(o.timing, t.quiet))
        self.assertFalse(np.shares_memory(o.timing, t.remind))
        for bad in (
            "assigned",
            "rating",
            "propensity",
            "home",
            "person",
            "delivery",
            "route",
            "survey",
            "hours",
            "gap",
        ):
            self.assertNotIn(bad, d2.FEATURES)
        pop.check_log(p, o)
        pop.check_oracle(o, t)
        self.assertTrue((np.isnan(o.rating)[o.route < 3]).all())
        self.assertTrue(np.all(o.propensity > 0.1))
        self.assertTrue(np.all(o.propensity < 0.90))
        indices = np.where(o.assigned & (o.route >= 3))
        i, j = indices[0][0], indices[1][0]
        old = t.quiet[i, j].copy()
        t.remind[i, j] = [1, 120, 120] if o.timing[i, j, 0] != 1 else [2, 120, 120]
        np.testing.assert_array_equal(old, t.quiet[i, j])
        with self.assertRaises(ValueError):
            pop.check_oracle(o, t)
        pop.check_log(p, o)

    def test_eligibility_and_replay(self):
        p, o, t = pop.generate(self.design, "test_open")
        self.assertEqual(set(np.unique(p.gate)), set(range(len(d2.REASONS))))
        self.assertFalse(o.assigned[p.gate != 0].any())
        self.assertFalse(o.propensity[p.gate != 0].any())
        for a, b in zip((p, o, t), pop.generate(self.design, "test_open"), strict=True):
            for key, value in a.export().items():
                np.testing.assert_array_equal(value, b.export()[key])
        p, o, t = pop.generate(self.design, "test_null")
        np.testing.assert_array_equal(t.quiet, t.remind)
        pop.check_oracle(o, t)

    def test_minutes_are_integrated_through_restarts(self):
        timing = np.array([[7, 19, 52], [25, 120, 120], [60, 80, 120], [120, 120, 120]])
        pop.validate_timing(timing)
        for w, expected in [(0, [0] * 4), (30, [18, 25, 30, 30]), (120, [40, 25, 100, 120])]:
            np.testing.assert_array_equal(pop.minutes(timing, w), expected)
        for bad in [[1, 2, 121], [2, 2, 4], [1, 120, 99], [1, 119, 119], [0, 1, 3]]:
            with self.assertRaises(ValueError):
                pop.validate_timing(np.array(bad))

    def test_invalid_feedback_gate_and_weights(self):
        p, o = self.p, self.o
        i, j = np.argwhere(~o.assigned)[0]
        for k, v in [("rating", 1), ("hours", 3), ("propensity", 0.99), ("route", 4), ("survey", 0.5)]:
            x = getattr(o, k).copy()
            x[i, j] = v
            with self.assertRaises(ValueError):
                pop.check_log(p, replace(o, **{k: x}))
        i, j = np.argwhere(o.assigned)[0]
        for k, v in [("x", 8), ("uniform", -1), ("gate", 3), ("day", 500), ("person", 2)]:
            a = getattr(p, k).copy()
            a[i] = v
            with self.assertRaises(ValueError):
                pop.check_panel(replace(p, **{k: a}), self.design, "train")
