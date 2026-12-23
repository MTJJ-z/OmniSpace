"""Contracts of the independent rare two-hour study."""

from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from omni import rare
from omni.series import ACTION, FIELDS, NAMES, STEPS

from .rare import compare, domains, locked, metrics, models, stopping


class TestRare(unittest.TestCase):
    def test_sources_freeze_and_development_barrier(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            for part in ("test_time", "test_unseen", "other"):
                with self.assertRaises(PermissionError):
                    domains.development(root, part)
            with self.assertRaises(FileNotFoundError):
                domains.final(root, "test_time")
            locked.freeze_file(root / "selection.json", {"status": "original"})
            with self.assertRaises(FileExistsError):
                locked.freeze_file(root / "selection.json", {"status": "later"})
            with self.assertRaises(ValueError):
                domains.prepare(root)
        self.assertTrue(set(domains.SEEDS).isdisjoint(domains.PILOTS))
        self.assertNotIn(20261223, domains.SEEDS)

    def test_slot_is_causal_and_private(self):
        thresholds = stopping.continuation([0.1, 0.2, 0.3, 0.5])
        self.assertEqual(thresholds[0], 0)
        self.assertTrue(all(b >= a for a, b in zip(thresholds, thresholds[1:], strict=False)))
        p = [0.02, 0.12, 0.91, 0.1, 0.1, 0.06, 0.2]
        alone = stopping.select(p, [0] * 7, range(7), thresholds)
        self.assertEqual(np.flatnonzero(alone).tolist(), [2])
        for prefix in range(1, 8):
            modified = p[:prefix] + [1.0] * (7 - prefix)
            a = stopping.select(modified, [0] * 7, range(7), thresholds)
            self.assertEqual(a[:prefix].tolist(), alone[:prefix].tolist())
        mixed = stopping.select(
            np.column_stack([p, np.ones(7)]).ravel(), [0, 1] * 7, np.repeat(np.arange(7), 2), thresholds
        )
        np.testing.assert_array_equal(mixed[::2], alone)
        self.assertEqual(sum(mixed), 2)
        self.assertEqual(sum(stopping.select([0.0] * 14, [4] * 14, range(14), thresholds)), 2)
        with self.assertRaises(ValueError):
            stopping.select(p, [0] * 7, [0, 2, 1, 3, 4, 5, 6], thresholds)
        with self.assertRaises(ValueError):
            stopping.select(p[:5], [0] * 5, range(5), thresholds)
        with self.assertRaises(ValueError):
            stopping.continuation([float("nan")])

    def test_missing_evidence_is_neither_class_and_still_charged(self):
        y = np.array([1, np.nan, 0, 1, 0, 0])
        reopened = np.array([1, np.nan, 1, 0, 1, 0])
        review = metrics.counts(np.array([True, True, True, False, False, False]), y, reopened)
        self.assertEqual(
            [review[k] for k in ("tp", "fp", "tn", "fn", "slots", "missed_evidence")],
            [1, 1, 2, 1, 3, 1],
        )
        self.assertAlmostEqual(review["precision"], 0.5)
        self.assertAlmostEqual(review["verified_per_slot"], 1 / 3)
        self.assertIsNone(metrics.ratio(1, 0))

    def test_inputs_exclude_targets_even_for_path_decomposition(self):
        rng = np.random.default_rng(61)
        x = np.zeros((230, STEPS, len(NAMES), len(FIELDS)), dtype=np.float32)
        x[..., 1] = 1
        x[..., 0] = rng.choice([-1.0, 1.0], size=x[..., 0].shape)
        a = rng.integers(0, len(ACTION), len(x))
        outcomes = rng.integers(0, 2, (len(x), 2)).astype(float)
        features = models.Inputs.build(x, a)
        for key in models.CANDIDATES:
            model, native = models.fit(key, features, outcomes, 61)
            p = models.forward(model, features)
            np.testing.assert_allclose(native(features), p, atol=1e-6)
            for j in (0, 7, 106):
                value = rare.predict(model, x[j], ACTION[a[j]])
                self.assertTrue(0 <= value <= 1 and math.isfinite(value))
                self.assertAlmostEqual(p[j], value, places=6)
            shuffled = np.arange(len(x))[::-1]
            another = models.Inputs.build(x[shuffled], a[shuffled])
            np.testing.assert_allclose(models.forward(model, another), p[shuffled], atol=1e-8)
            if key in models.TREES:
                self.assertEqual(sum(len(h["trees"]) for h in model["heads"]), 56)
        self.assertAlmostEqual(rare.combine([0.7, 0.1, 0.8]), 0.59)
        with self.assertRaises(ValueError):
            rare.predict(model, x[0], "performed")
        with self.assertRaises(ValueError):
            models.Inputs.build(x, np.full(len(x), -1))

    def test_choice_and_paired_signs(self):
        values = {
            key: {"brier": 0.03, "review": {"verified_per_slot": 0.03}} for key in models.CANDIDATES
        }
        values["path"] = {"brier": 0.03012, "review": {"verified_per_slot": 0.04}}
        values["trees"] = {"brier": 0.03065, "review": {"verified_per_slot": 0.08}}
        self.assertEqual(compare.choice(values, values)["selected"], "path")
        homes = np.array([[3, 10, 2, 1, 1, 2], [3, 10, 2, 1, 1, 2]])
        base = {key: homes for key in values}
        base["path"] = np.array([[1, 10, 2, 2, 0, 2]] * 2)
        ci = compare.intervals([base, base], "path")["trees"]
        self.assertAlmostEqual(ci["brier"]["delta"], -0.2)
        self.assertAlmostEqual(ci["recall"]["high"], 0.5)
        self.assertAlmostEqual(ci["verified_per_slot"]["low"], 0.5)
