from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from .assessment import quota
from .protocol import FINAL_FILES, finish, lock, unlock, verify
from .seal import TEST, digest, write_json


class LockTest(TestCase):
    def test_retrospective_equal_cost(self):
        y = np.array([0, 1, 0, 1, 1, 0, 0, 1, 0, 0] + [np.nan] * 12)
        p = np.full(len(y), 0.3)
        equal = quota(y, p)
        self.assertEqual(equal["k"], 1)
        self.assertAlmostEqual(equal["tp"], 0.4)
        self.assertAlmostEqual(equal["fp"], 0.6)
        p[1] = 0.81
        self.assertEqual(quota(y, p)["tp"], 1.0)
        self.assertEqual(quota(np.full(len(y), np.nan), p), {"n": 0})

    def test_changed_decision_blocks_before_access(self):
        with (
            TemporaryDirectory() as td,
            patch("experiments.protocol.record") as record,
            patch("experiments.protocol.evaluation") as loader,
        ):
            root = Path(td)
            record.return_value = {
                "manifest": "a",
                "pilot": True,
                "state": "model-a",
                "diagnostic_head": "none",
            }
            lock(root, True)
            with self.assertRaises(FileExistsError):
                lock(root, True)
            record.return_value["state"] = "other"
            with self.assertRaises(PermissionError):
                unlock(root)
            loader.assert_not_called()
            self.assertFalse((root / "opened.json").exists())

    def test_only_matching_resumption(self):
        with (
            TemporaryDirectory() as td,
            patch("experiments.protocol.record") as record,
            patch("experiments.protocol.evaluation") as loader,
        ):
            root = Path(td)
            record.return_value = {
                "manifest": "a",
                "pilot": True,
                "state": "model",
                "diagnostic_head": "none",
            }
            lock(root, True)
            loader.return_value = {}
            _, d = unlock(root)
            self.assertEqual(tuple(d), TEST)
            old = digest(root / "opened.json")
            unlock(root)  # an interrupted identical run
            self.assertEqual(digest(root / "opened.json"), old)
            for name in FINAL_FILES:
                write_json(root / "evaluation" / (name + ".json"), {"real": False})
            finish(root)
            with self.assertRaises(PermissionError):
                unlock(root)
            self.assertEqual(verify(root), {"real": False})
            write_json(root / "evaluation/heads-and-policy.json", {"real": True})
            with self.assertRaises(ValueError):
                verify(root)
