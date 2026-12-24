import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from omni import type_archive as archive
from tools.verify_types import verify


class TypeArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trace = json.loads(archive.DATA.read_bytes())

    def test_experiment_and_exact_coverage(self):
        metrics = verify(self.trace)
        self.assertEqual((metrics["entities"], metrics["channels"]), (23, 25))
        self.assertEqual(
            metrics["decisions"], {"sent": 3, "signal_type_changed": 6, "binding_changed": 6}
        )
        self.assertEqual(metrics["post_recheck"], 0)
        expected = {"full": 17, "class": 4, "period": 17, "unit": 9, "domain": 2}
        self.assertEqual({k: v["resolution"]["auto"] for k, v in metrics["masks"].items()}, expected)
        self.assertEqual(metrics["masks"]["full"]["present_auto"], 16)
        for m in metrics["masks"].values():
            self.assertEqual(m["auto_errors"], 0)
        report = archive.report()
        self.assertEqual(report["sha256"], archive.DIGEST)
        self.assertNotIn("control_service", report)
        report["inventory"].clear()
        self.assertEqual(len(archive.report()["inventory"]), 25)

    def reject(self, path, value):
        record = deepcopy(self.trace)
        dest = record
        *parts, key = path
        for atom in parts:
            dest = dest[atom]
        dest[key] = value
        with self.subTest(path=path), self.assertRaises(AssertionError):
            verify(record)

    def test_capture_contract_and_missing_channels(self):
        self.reject(("sources", "gate.py"), "0" * 64)
        self.reject(("role",), "owner")
        self.reject(("external_messages",), False)
        self.reject(("inventory", 1, "context"), "excluded")
        self.reject(("inventory", 1, "device_class"), "door")
        self.reject(("inventory", 3, "attribute"), "current_temperature")
        self.reject(("inventory", 4, "present"), True)
        self.reject(("inventory", 9, "entity"), "binary_sensor.kitchen")
        self.reject(("inventory", 10, "state_class"), "total")
        self.reject(("inventory", 10, "unit"), "kWh")
        self.reject(("inventory", 22, "state"), "off")
        self.reject(("inventory", 24, "event_type"), "press")

    def test_reader_and_review_separation(self):
        self.reject(("stream", 1, "value"), False)
        self.reject(("stream", 1, "closed"), False)
        self.reject(("stream", 2, "gaps"), [])
        self.reject(("stream", 3, "count"), 2)
        self.reject(("stream", 4, "version"), 1)
        self.reject(("stream", 4, "at"), self.trace["stream"][1]["at"])
        self.reject(("commands",), 0)
        self.reject(("checks", 0, "commands", 0, "retained"), True)
        self.reject(("checks", 0, "commands", 0, "received"), self.trace["checks"][1]["at"])
        self.reject(("checks", 0, "commands", 0, "command", "setpoint"), 27)
        self.reject(("checks", 2, "matched"), True)
        self.reject(("checks", 2, "initial_count"), False)
        self.reject(("checks", 3, "probe"), False)
        self.reject(("checks", 4, "again"), "sent")
        self.reject(("checks", 7, "commands"), self.trace["checks"][0]["commands"])
        self.reject(("checks", 9, "live"), self.trace["checks"][9]["version"])
        self.reject(("checks", 10, "seen"), "motion")
        self.reject(("checks", 11, "native"), "occupancy")
        self.reject(("checks", 12, "override"), None)
        self.reject(("checks", 13, "choice"), "confirm")
        self.reject(("checks", 14, "again_at"), self.trace["checks"][14]["at"] + 61)

    def test_unpinned_file_fails_closed(self):
        with TemporaryDirectory() as path, patch.object(archive, "DATA", Path(path) / "type.json"):
            with self.assertRaises(ValueError):
                archive.report()
            archive.DATA.write_text("{}")
            with self.assertRaisesRegex(ValueError, "版本"):
                archive.report()
