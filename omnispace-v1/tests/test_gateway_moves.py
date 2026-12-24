"""Audit both orderings and check the waiting interval on every area change."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from omni import cyd_archive
from tools.ha_moves import ORDERS, verify


class AreaChanges(unittest.TestCase):
    def setUp(self):
        self.raw = cyd_archive.MOVES.read_bytes()
        self.run = json.loads(self.raw)

    def test_order_and_no_command(self):
        summary = verify(self.run)
        self.assertEqual(summary["moves"], 60)
        self.assertEqual(summary["per_order"], 20)
        self.assertEqual(summary["rejected"], 60)
        self.assertEqual(summary["commands"], 0)
        self.assertGreaterEqual(summary["observed_before_ack"], 20)
        for order in ORDERS:
            self.assertEqual(sum(row["order"] == order for row in self.run["moves"]), 20)
        loaded = cyd_archive.moves()
        self.assertEqual(loaded["sha256"], cyd_archive.MOVES_SHA)
        self.assertEqual(loaded["moves"], self.run["moves"])
        loaded["moves"][0]["order"] = "bad"
        self.assertEqual(cyd_archive.moves()["moves"][0]["order"], ORDERS[0])

    def test_do_not_use_wrong_timing_or_leaky_evidence(self):
        for fields in (
            {"boot": 2},
            {"received": 0},
            {"held": 0},
            {"order": "receipt_first"},
            {"received": float("inf")},
            {"outcome": "accepted"},
            {"before": "on"},
            {"registry": 16},
            {"params": {"empty": True}},
            {"after": "unavailable"},
            {"room": "主卧"},
            {"blocked": 0},
            {"released": 0},
            {"ack_sequence": False},
            {"revision": 1.3},
        ):
            with self.subTest(fields=fields):
                other = deepcopy(self.run)
                other["moves"][0].update(fields)
                with self.assertRaises(AssertionError):
                    verify(other)
        for key, val in (
            ("ir", 1),
            ("commands", 1),
            ("raw", []),
            ("physical", True),
            ("observations", "owner"),
        ):
            with self.subTest(field=key), self.assertRaises(AssertionError):
                verify(self.run | {key: val})
        with self.assertRaises(AssertionError):
            verify(self.run | {"moves": self.run["moves"][:-1]})

    def test_its_digest_is_independent_of_the_original_trace(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "unavailable"
            with patch.object(cyd_archive, "MOVES", f):
                with self.assertRaises(ValueError):
                    cyd_archive.moves()
                f.write_bytes(self.raw + b" ")
                with self.assertRaises(ValueError):
                    cyd_archive.moves()
                self.assertTrue(cyd_archive.overview()["available"])
