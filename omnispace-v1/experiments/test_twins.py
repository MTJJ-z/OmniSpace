"""Leakage controls are part of the test, not model candidates."""

import unittest

import numpy as np

from .twins import N_PAIRS, cohort, memory_predictions, paired_score


class TwinControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paired, cls.replies = cohort(13)[2:]

    def test_explicit_or_timing_only(self):
        blocked = memory_predictions([(None, None)] * 2 * N_PAIRS)
        for p in blocked.values():
            np.testing.assert_array_equal(p, 0.5)
        seen = memory_predictions(self.replies)
        np.testing.assert_array_equal(seen["before_reply"], 0.5)
        np.testing.assert_array_equal(seen["revoke"], 0.5)
        np.testing.assert_array_equal(seen["no_memory"], 0.5)
        self.assertGreater(np.count_nonzero(seen["after_reply"] != 0.5), 0)

    def test_injected_leak_rejected(self):
        _, _, labels, inverse = self.paired
        with self.assertRaises(AssertionError):
            paired_score(labels * 0.8 + 0.1, labels, inverse)
        self.assertEqual(
            paired_score(np.full_like(labels, 0.68, dtype=float), labels, inverse)["accuracy"], 0.5
        )
