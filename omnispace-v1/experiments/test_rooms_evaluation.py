"""Audit the data boundary and the denominators used for model comparisons."""

import unittest
from dataclasses import replace

import numpy as np

from experiments.rooms import families as f
from experiments.rooms import metrics, panels
from experiments.rooms.inputs import mask
from omni import room_channels as c


class Measurement(unittest.TestCase):
    def test_quota_uses_predictions_only(self):
        y = np.array([np.nan, 1.0, 0.0, 1.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0.0])
        x = np.array([1.0, 1.0, 1.0, 0.3, 0.3, 0.2, 0.1, 0.1, 0.1, 0.1])
        result = metrics.review(y, x)
        self.assertEqual(result["slots"], 1)
        for k in ("hit", "false_alarm", "unknown"):
            self.assertAlmostEqual(result[k], 1 / 3)
        self.assertAlmostEqual(result["miss"], 5 - 1 / 3)
        # Scoring a missing outcome later changes no slot.
        y[0] = 0
        self.assertEqual(metrics.review(y, x)["hit"], result["hit"])
        for v in ([], [np.nan]):
            with self.assertRaises(ValueError):
                metrics.allocate(np.array(v))

    def test_no_supervision_means_no_aggregate(self):
        y = np.zeros((2, 5))
        p = np.full_like(y, 0.5)
        self.assertEqual(metrics.loss(y, p)["macro"], 0.25)
        y[:, 0] = np.nan
        result = metrics.detailed(y, p, True)
        self.assertIsNone(result["macro"])
        self.assertEqual(result["tasks"]["typical"]["review"]["unknown"], 1)
        self.assertEqual(result["tasks"]["on5m"]["fp"], 2)
        with self.assertRaises(ValueError):
            metrics.loss(y, p + 1.0)

    def test_ten_bins_and_count_conservation(self):
        rng = np.random.default_rng(129)
        y = rng.integers(2, size=(247, 5)).astype(float)
        y[::3, 3] = np.nan
        stats = metrics.detailed(y, rng.uniform(size=y.shape), True)
        for row in stats["tasks"].values():
            self.assertEqual(row["n"] + row["missing"], 247)
            self.assertEqual(row["n"], sum(r["n"] for r in row["bins"]))
            b = row["review"]
            self.assertEqual(b["slots"], 24)
            self.assertAlmostEqual(b["hit"] + b["false_alarm"] + b["unknown"], 24)
            self.assertAlmostEqual(b["hit"] + b["miss"], row["tp"] + row["fn"])

    def test_household_intervals_are_paired(self):
        _, book = panels.build(f.PILOT[0], f.Design.pilot(), "calibrate")
        truth = np.nan_to_num(book.y)
        perfect = truth.copy()
        wrong = 1.0 - truth
        a = metrics.paired(book, perfect, wrong)
        self.assertEqual(len(a), len(set(book.home)))
        stat = metrics.interval([a, a])
        self.assertEqual(stat["delta"], -1.0)
        self.assertEqual(stat["home95"], [-1.0, -1.0])
        self.assertEqual(stat["seed95"], [-1.0, -1.0])
        self.assertEqual(metrics.interval([a, -a * np.array([1, -1])[None, :, None]])["delta"], 0.0)


class Panels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = f.Design.pilot()
        cls.seed = f.PILOT[0]

    def test_training_exposure_changes_only_power_and_is_by_home(self):
        inputs, book = panels.build(self.seed, self.d, "fit")
        exposed = panels.exposure(self.seed, self.d)
        self.assertTrue(exposed.any())
        self.assertTrue((~exposed).any())
        for key in set(book.home):
            self.assertEqual(len(set(exposed[book.home == key])), 1)
        a, b = (inputs[k].encode() for k in ("main", "varied"))
        np.testing.assert_array_equal(a[~exposed], b[~exposed])
        np.testing.assert_array_equal(mask(a, True), mask(b, True))
        self.assertTrue((a != b).any())

    def test_held_out_profile_does_not_change_target_or_leak(self):
        cases, book = panels.build(self.seed, self.d, "test_new")
        assert set(cases) == set(panels.scenarios("test_new"))
        self.assertIn("cycling", cases)
        self.assertNotIn("cycling", panels.scenarios("valid_new"))
        self.assertNotIn("cycling", panels.scenarios("calibrate"))
        ref = mask(cases["main"].encode(), True)
        for k in ("shifted", "no_meter", "cycling"):
            np.testing.assert_array_equal(mask(cases[k].encode(), True), ref)
        for view in cases.values():
            invalid = view.state != c.OK
            self.assertTrue((view.values[invalid] == 0).all())
            self.assertTrue((view.age[invalid] == 0).all())
            self.assertTrue(np.isfinite(view.encode()).all())
        self.assertTrue((cases["no_age"].age == 0).all())
        self.assertTrue((cases["no_history"].state[:, :, :-1] == c.MISSING).all())
        self.assertEqual(set(np.unique(cases["no_quality"].state)), {c.OK, c.MISSING})
        with self.assertRaises(ValueError):
            replace(book, y=np.ones_like(book.y) * 3).check()

    def test_diagnostics_are_explicit(self):
        cases, book = panels.build(self.seed, self.d, "valid_time")
        before = cases["main"]
        self.assertEqual(len(book), self.d.review * len(self.d.days("valid_time")))
        self.assertNotIn("cycling", cases)
        self.assertTrue((cases["move"].state[:, 5, :2] == c.PRIOR).all())
        self.assertTrue((cases["unverified"].state[:, 6, 2:] == c.INVALID).all())
        self.assertTrue((cases["replacement"].state[:, 0, :2] == c.PRIOR).all())
        self.assertFalse(np.array_equal(cases["move"].encode(), cases["stale_map"].encode()))
        with self.assertRaises(ValueError):
            panels.without(before, "wrong")
        with self.assertRaises(ValueError):
            panels.cycling(None, self.seed, "valid_time")
        with self.assertRaises(ValueError):
            panels.scenarios("validation")
