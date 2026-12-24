"""Known-probability examples with exact finite-sample solutions."""

import unittest
from dataclasses import replace

import numpy as np

from experiments.d2 import effect as e


def table():
    # Two strata. Treated people are more often drawn from the high usage group.
    a = np.tile([1, 0, 0, 0, 1, 1, 1, 0], 32).astype(bool)
    high = np.tile([0] * 4 + [1] * 4, 32).astype(bool)
    p = np.where(high, 0.75, 0.25)
    y = np.where(high, 70.0, 10.0) - np.where(a, np.where(high, 30.0, 6.0), 0)
    delivered = a & (np.arange(len(a)) % 8 != 4)
    rated = delivered & (np.arange(len(a)) % 8 != 5)
    rating = np.where(rated, np.where(high, 1.0, -1.0), np.nan)
    row = e.Counter(
        a,
        p,
        y,
        np.minimum(y, 30),
        np.zeros_like(a),
        np.full_like(p, 33.0),
        np.full_like(p, 17.0),
        np.where(delivered, 3, np.where(a, 2, 0)),
        rating,
        np.where(rated, 72, -1),
        np.where(high, np.nan, 1.0),
        high,
    )
    h = np.arange(len(a)) // 2
    return row, np.ones(len(a), dtype=bool), h, h // 32


class Estimates(unittest.TestCase):
    def test_equal_arms_poststratified(self):
        d, mask, h, s = table()
        report, vector = e.observed(d, mask, h, s)
        self.assertGreater(report["support"]["effective"]["quiet"], 40)
        self.assertLess(report["naive"], 0)
        self.assertAlmostEqual(report["snips"], 18.0)
        self.assertAlmostEqual(report["estimates"]["ips"]["mean"], 18.0)
        self.assertAlmostEqual(report["estimates"]["effect"]["mean"], 18.0)
        self.assertAlmostEqual(report["estimates"]["direct"]["mean"], 16.0)
        self.assertAlmostEqual(vector["effect"].mean(), 18.0)
        self.assertAlmostEqual(report["complaints_per_receipt"]["lower"], 0.6)
        self.assertAlmostEqual(report["complaints_per_receipt"]["upper"], 0.8)
        self.assertAlmostEqual(report["complaints_per_person"][0], 0.5)
        self.assertAlmostEqual(report["complaints_per_person"][1], 2 / 3)
        self.assertEqual(report["ratings"][0]["rated"], 0)
        self.assertEqual(report["ratings"][-1]["rated"], 64)
        self.assertEqual(report["ratings"][-1]["unknown"], 32)
        self.assertEqual(report["failed"], 32)
        # Failed attempts are retained with their assigned, not delivered, weight.
        self.assertAlmostEqual(report["estimates"]["receipt"]["mean"], 5 / 6)
        self.assertAlmostEqual(report["outage"]["reduction"][0], -57.0)
        self.assertAlmostEqual(report["outage"]["reduction"][1], 63.0)

    def test_no_offer_contributes_zero_without_inflating_selection(self):
        d, mask, h, s = table()
        extended = np.repeat([True, False], len(mask))
        report, v = e.observed(d, extended, np.arange(len(extended)) // 2, np.tile(s, 2))
        self.assertAlmostEqual(report["snips"], 9.0)
        self.assertAlmostEqual(report["estimates"]["effect"]["mean"], 9.0)
        self.assertEqual(v["ips"][~extended].sum(), 0)
        self.assertEqual(report["planned"], 256)

    def test_stops_before_imputing_uncovered_choices(self):
        d, mask, h, s = table()
        for p, reason in [
            (1, "no_overlap"),
            (0, "no_overlap"),
            (0.01, "weak_overlap"),
            (0.99, "weak_overlap"),
            (np.nan, "unknown_probability"),
        ]:
            bad = replace(d, p=np.full_like(d.p, p))
            report, v = e.observed(bad, mask, h, s)
            self.assertEqual(report["support"]["status"], reason)
            self.assertNotIn("estimates", report)
            self.assertFalse(v)
        self.assertEqual(e.support(np.zeros_like(d.a), d.p)["status"], "small_sample")
        self.assertEqual(e.support(d.a[:0], d.p[:0])["status"], "no_opportunity")
        with self.assertRaises(ValueError):
            e.residual(d.a, np.zeros_like(d.p), d.minutes, d.q0, d.q1)

    def test_nobody_answered_does_not_identify_help_or_harm(self):
        d, mask, h, s = table()
        d = replace(
            d,
            rating=np.full_like(d.p, np.nan),
            hours=np.full_like(d.hours, -1),
            survey=np.full_like(d.p, np.nan),
            gap=np.ones_like(d.a),
        )
        report, _ = e.observed(d, mask, h, s)
        self.assertIsNone(report["complaints_per_receipt"]["responders_only"])
        self.assertAlmostEqual(report["complaints_per_receipt"]["upper"], 1.0)
        self.assertEqual(report["survey"]["reduction"], [-1.0, 1.0])
        np.testing.assert_allclose(report["outage"]["reduction"], [-120.0, 120.0])
        self.assertAlmostEqual(report["estimates"]["effect"]["mean"], 18.0)
        with self.assertRaises(ValueError):
            e.observed(replace(d, rating=np.zeros_like(d.p)), mask, h, s)

    def test_two_independent_cluster_summaries(self):
        x = np.repeat([1.0, 3.0, 7.0, 9.0], 2)
        h = np.repeat(np.arange(4), 2)
        seed = h // 2
        m = e.paired(x, h, seed)
        self.assertEqual(m["per_seed"], [2.0, 8.0])
        self.assertEqual(m["mean"], 5.0)
        self.assertAlmostEqual(m["household_95"][0], 5.0 - 1.96 / np.sqrt(2))
        self.assertLess(m["seed_t_95"][0], 0.0)
        with self.assertRaises(ValueError):
            e.paired(x, h, np.tile([0, 1], 4))
        with self.assertRaises(ValueError):
            e.paired(x[:-1], h[:-1], seed[:-1])
