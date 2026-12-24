"""All ML tests stay on pilot households. No held-out study files are opened."""

import unittest
from dataclasses import replace

import numpy as np

from experiments.d2 import models as m
from experiments.d2 import population as p
from experiments.d2.portable import inspect
from omni import d2


class Training(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = p.Design(p.PILOT[0], True)
        panel, log, _ = p.generate(cls.design, "train")
        cal, clog, _ = p.generate(cls.design, "cal")
        cls.model = m.train(panel, log, cal, clog, cls.design.seed)
        cls.panel = cal
        cls.log = clog

    def test_portable_unequal_availability(self):
        panel, _, _ = p.generate(self.design, "test_open")
        receipt = inspect(panel, self.model, limit=24)
        self.assertLess(receipt["max_abs"], 1e-10)
        self.assertEqual(receipt["values"], (panel.gate == 0).sum() * len(self.model["heads"]))
        self.assertEqual(receipt["trajectories"], len(m.ARMS) * 24)

    def test_prices_only_fitted_to_past_exposures(self):
        test = np.array([[99.0, 2.0, 4.0, 1.0], [121.0, 4.0, 6.0, 3.0]])
        self.assertEqual(m.prices(test), [5.0, 5.0, 2.0])
        self.assertEqual(sum(self.model["checks"]["folds"]), 256)
        self.assertEqual(self.model["checks"]["contexts"], 2048)
        self.assertEqual(self.model["checks"]["priced"], 384)
        with self.assertRaises(ValueError):
            m.train(self.panel, self.log, self.panel, self.log, self.design.seed)

    def test_no_exposure_to_another_member_or_later_opening(self):
        panel = self.panel
        before = m.replay(panel, self.model)
        self.assertFalse((before.selected < 0).any())
        shuffled = replace(panel, x=panel.x.copy())
        shuffled.x[1::2] = 0
        after = m.replay(shuffled, self.model)
        for k, v in before.export().items():
            np.testing.assert_array_equal(v[::2], after.export()[k][::2])
        for j in (0, 1, 2, 3):
            poisoned = replace(panel, x=panel.x.copy())
            poisoned.x[:, j:] = 99
            earlier = m.replay(poisoned, self.model, through=j)
            np.testing.assert_array_equal(
                earlier.selected, np.where(before.selected < j, before.selected, -1)
            )
            self.assertTrue(np.isnan(earlier.q0[:, j:]).all())
            np.testing.assert_array_equal(earlier.q1[:, :j], before.q1[:, :j])

    def test_never_force_through_gates_or_reuse_budget(self):
        p1 = replace(self.panel, gate=np.full_like(self.panel.gate, 1))
        zero = m.replay(p1, self.model)
        self.assertTrue((zero.selected == -1).all())
        self.assertTrue(np.isnan(zero.q1).all())
        self.assertTrue(np.isnan(zero.appraisal).all())
        p1.gate[:, -1] = 0
        forced = m.replay(p1, self.model)
        self.assertTrue((forced.selected == d2.SLOTS - 1).all())

    def test_controlled_missing_appraisals(self):
        with self.assertRaises(ValueError):
            m.appraise(
                self.panel.x[:, 0],
                np.full(len(self.panel.x), np.nan),
                self.panel.x[:, 1],
                self.log.rating[:, 1],
                self.design.seed,
            )
