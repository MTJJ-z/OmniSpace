import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import numpy as np

from omni.series import ACTION, HIDDEN_INDEX, HISTORY, NAMES, TASKS, frame, select_view, sequence

from .population import Design, population, subsequent
from .seal import TEST, development, evaluation, inspect_design, seal


class PopulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = population(Design(8, 4, 99173))

    def test_temporal_and_group_isolation(self):
        inspect_design(self.data)
        cold = self.data["val_unseen"]
        zero = cold["day"] == 34
        self.assertFalse(np.any(cold["x"][zero, :HISTORY]))
        self.assertTrue(np.any(cold["x"][~zero, :HISTORY]))
        self.assertFalse(np.any(cold["x"][:, -3:, NAMES.index("return30")]))
        d = self.data["fit"]
        last = d["day"] * 86400 + d["reply_delay"] >= 32 * 86400
        self.assertTrue(np.isnan(d["y"][last, -3:]).all())

    def test_timing_and_interventions(self):
        d = self.data["fit"]
        manual = np.isfinite(d["y"][:, TASKS.index("self30m")])
        self.assertTrue((d["action"][manual] == ACTION.index("quiet")).all())
        self.assertTrue(d["actor_known"][manual].all())
        self.assertTrue(d["usable"][manual].all())
        self.assertTrue(np.isnan(d["y"][d["delivered"] == 0, TASKS.index("value")]).all())
        mask = d["action"] == ACTION.index("heat_only")
        self.assertFalse(d["shared"][mask].any())
        self.assertTrue(d["requested"][mask].all() and d["safe"][mask].all())
        self.assertTrue((d["y"][d["exact30"] > 0, TASKS.index("self30m")] == 1).all())
        self.assertEqual(subsequent(10, 3600, 7199), (False, False, True, 3609 / 7200))
        self.assertEqual(subsequent(7201, 1e7, 2e7), (True, True, False, 1.0))
        self.assertFalse(
            (d["eligible"][(d["member"] < 0) | (d["conflict"] > 0) | (d["exception"] > 0)]).any()
        )

    def test_group_mask_and_cold_start(self):
        d = self.data["fit"]
        baseline = d["x"][15].copy()
        tainted = baseline.copy()
        tainted[:, HIDDEN_INDEX] = 4.0
        np.testing.assert_allclose(select_view(baseline, True), select_view(tainted, True))
        self.assertFalse(np.allclose(select_view(baseline), select_view(tainted)))
        self.assertFalse(np.any(sequence([], [frame({})] * 3)[:HISTORY]))
        unavailable = frame({"bath_occupied": None})[NAMES.index("bath_occupied")]
        empty = frame({"bath_occupied": False})[NAMES.index("bath_occupied")]
        stale = frame({"bath_occupied": False}, {"bath_occupied": 121})[NAMES.index("bath_occupied")]
        self.assertEqual([unavailable[1], empty[1], stale[1]], [0, 1, 0])

    def test_replacement_breaks_channels(self):
        for d in self.data.values():
            old = d["x"][d["swapped"] == 1, :HISTORY]
            for key in ("heating", "power", "drying", "vent", "return30"):
                self.assertFalse(old[:, :, NAMES.index(key)].any())

    def test_cannot_tune_on_a_sealed_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                seal(root, Design(4, 2, 701))
            self.assertEqual(set(development(root, "fit")), {"x", "y", "action"})
            with self.assertRaises(FileExistsError):
                seal(root, Design(4, 2, 701))
            for name in TEST:
                with self.assertRaises(PermissionError):
                    development(root, name)
                with self.assertRaises(FileNotFoundError):
                    evaluation(root, name)

    def test_individual_family_determinism(self):
        other = population(Design(9, 2, 99173))
        for key in self.data["fit"]:
            a = self.data["fit"][key]
            np.testing.assert_array_equal(a, other["fit"][key][: len(a)])
