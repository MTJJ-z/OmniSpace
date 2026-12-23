"""Test inference and masks without passing simulator internals to the candidate."""

import unittest

import numpy as np

from omni.light import flatten_one, score_light
from omni.series import ACTION, FIELDS, HIDDEN_INDEX, NAMES, STEPS, TASKS, select_view

from .baselines import BASELINES, Baseline
from .inference import Predictor
from .population import Design, population
from .views import calibrate, fit_calibration, flatten


class Lightweight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = population(Design(12, 3, 31981))
        cls.train = {k: data["fit"][k] for k in ("x", "y", "action")}
        cls.x = data["val_time"]["x"]
        cls.a = data["val_time"]["action"]

    def test_exact_thresholds(self):
        # Keeping a different number of significant bits here reversed splits
        # at n/7 and changed an observed probability by 0.0425.
        x = np.random.default_rng(7301).uniform(-1, 1, (48, STEPS, len(NAMES), len(FIELDS))).astype("f")
        x[:, :, :, 1] = (x[:, :, :, 1] > 0).astype("f")
        action = np.arange(len(x)) % 3
        for k in ("summary", "history", "snapshot"):
            for v in ("typical", "intent", "future"):
                actual = [
                    flatten_one(select_view(row.tolist(), typical=v == "typical"), k, ACTION[a], v)
                    for row, a in zip(x, action, strict=True)
                ]
                expected = flatten(x, action, strategy=k, view=v)
                np.testing.assert_array_equal(actual, expected)

    def test_all_outputs(self):
        for name in BASELINES:
            with self.subTest(name=name):
                model = Baseline(name, 37)
                model.fit(**self.train)
                exported = model.export()
                for drop in [(), ("water", "heating")]:
                    predicted = model.predict(self.x, self.a, drop)
                    out = np.array(
                        [
                            list(
                                score_light(
                                    exported, x, ACTION[a], drop=drop, calibrated=False
                                ).values()
                            )
                            for x, a in zip(self.x.tolist(), self.a, strict=True)
                        ]
                    )
                    np.testing.assert_allclose(out, predicted, atol=1e-6)
                    replay = Predictor(exported)(self.x, self.a, "raw", drop=drop)
                    np.testing.assert_allclose(out, replay, atol=1e-6)
                altered = self.x.copy()
                altered[:, :, HIDDEN_INDEX] = 1
                np.testing.assert_array_equal(
                    model.predict(altered, self.a)[:, 0], model.predict(self.x, self.a)[:, 0]
                )
                altered = model.predict(self.x, (1 + self.a) % 3)
                original = model.predict(self.x, self.a)
                np.testing.assert_array_equal(altered[:, [0, -3, -2, -1]], original[:, [0, -3, -2, -1]])

    def test_no_unverified_negatives(self):
        p = np.linspace(0, 1, 120)[:, None] * np.ones((1, len(TASKS)))
        y = np.full(p.shape, np.nan)
        y[-50:] = 0
        np.testing.assert_array_equal(calibrate(p, fit_calibration(p, y)), p)
        self.assertEqual(p.shape[1], 12)
