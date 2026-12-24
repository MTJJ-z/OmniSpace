"""Check the post-hoc calculation on pilot-only data."""

import unittest
from dataclasses import replace
from itertools import product

import numpy as np

from experiments.d2.effect import paired
from experiments.eligible import resample, score
from experiments.test_eligible import pilot


class Assignment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = [pilot(seed, "null") for seed in (6173, 7297)]
        cls.fixed = resample.fixed(cls.parts)

    def test_formula_and_shared_draw(self):
        d = self.fixed
        np.testing.assert_array_equal(d.delta, 0)
        self.assertTrue(d.same.any())
        self.assertTrue((~d.same).any())
        np.testing.assert_array_equal(d.logged[d.same, 0], d.logged[d.same, 1])
        np.testing.assert_array_equal(d.slope[d.same], 0)
        direct = score.evaluate([p[:-1] for p in self.parts])["eligible"]["arms"]["linear"]["vs_agent"][
            "effect"
        ]
        self.assertAlmostEqual(d.evaluate(d.logged).mean(), direct["mean"])
        # Exact enumeration for a single discordant person.
        i = np.flatnonzero(~d.same)[0]
        probs = d.probability[i]
        terms = 0.0
        total = 0.0
        for a in map(np.array, product([0, 1], repeat=2)):
            mass = np.prod(np.where(a, probs, 1 - probs))
            value = np.sum((probs - a) * d.slope[i])
            terms += mass * value
            total += mass * value**2
        self.assertAlmostEqual(terms, 0.0)
        self.assertAlmostEqual(total, np.sum(probs * (1 - probs) * d.slope[i] ** 2))
        with self.assertRaises(ValueError):
            d.evaluate(d.logged.astype(float))

    def test_fast_intervals_match_reference(self):
        view, _, _, batch = score.population(self.parts, "eligible")
        d = self.fixed
        rows = np.array([d.evaluate(d.logged), d.evaluate(~d.logged), np.zeros(len(batch))])
        m, h, s = resample.intervals(rows, d.batches)
        for j, row in enumerate(rows):
            x = paired(row, view.home, batch)
            self.assertAlmostEqual(x["mean"], m[j])
            self.assertAlmostEqual(x["household_95"][0], m[j] - h[j])
            self.assertAlmostEqual(x["seed_t_95"][1], m[j] + s[j])

    def test_seeded_simulation_and_refusals(self):
        view, _, _, batch = score.population(self.parts, "eligible")
        d = self.fixed
        estimate = paired(d.evaluate(d.logged), view.home, batch)
        truth = paired(d.delta, view.home, batch)
        a = resample.repeat(self.parts, estimate, truth, 1024, 7441)
        self.assertEqual(a, resample.repeat(self.parts, estimate, truth, 1024, 7441))
        self.assertEqual(sum(a["histogram"]["counts"]), 1024)
        self.assertLessEqual(a["both_positive"]["count"], a["household_positive"]["count"])
        self.assertLess(abs(a["empirical_mean"] - truth["mean"]), 5 * a["assignment_sd"] / 32)
        self.assertLess(abs(a["empirical_sd"] / a["assignment_sd"] - 1), 0.15)
        with self.assertRaises(ValueError):
            resample.repeat(self.parts, estimate | {"mean": 50}, truth, 32, 7441)
        bad = list(self.parts)
        stream = bad[0][1]
        bad[0] = (bad[0][0], replace(stream, home=np.roll(stream.home, 1)), *bad[0][2:])
        with self.assertRaises(ValueError):
            resample.fixed(bad)
