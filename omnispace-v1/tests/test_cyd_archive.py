import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from omni import cyd_archive as archive
from omni import lab


class GatewayPrefixes(unittest.TestCase):
    def test_separate_observer_and_instrument_prefixes(self):
        info = archive.overview()
        self.assertTrue(info["available"])
        self.assertFalse({"events", "readings", "trace", "outcomes", "loopback"} & set(info))
        raw = json.loads(archive.DATA.read_bytes())["events"]
        cuts = [i for i, e in enumerate(raw) if e["kind"] == "read"]
        self.assertEqual(len(cuts), info["steps"])
        for step, i in enumerate(cuts):
            public = archive.inspect("ha", step)
            private = archive.inspect("bench", step)
            self.assertEqual(private["trace"], raw[: i + 1])
            self.assertEqual(public["readings"], private["readings"])
            self.assertEqual(len(public["readings"]), step + 1)
            self.assertEqual(public["services"], private["services"])
            self.assertEqual(public["readings"][-1]["states"], raw[i]["states"])
            self.assertEqual(set(public), {"view", "readings", "services", "step"})
            for key in ("trace", "boot", "seq", "held", "release", "session", "leds", "uptime_ms"):
                self.assertNotIn('"' + key + '"', json.dumps(public))
            for rows in ("readings", "services"):
                self.assertTrue(all(x["t"] <= raw[i]["t"] for x in public[rows]))
            private["trace"][-1]["states"]["led"] = "red"
            self.assertNotEqual(archive.inspect("ha", step)["readings"][-1]["states"]["led"], "red")

    def test_unknown_even_when_instrument_saw_execution(self):
        after = archive.inspect("bench", 9)
        receipt = next(x for x in after["trace"] if x["kind"] == "ack" and x["command"] == 3)
        self.assertTrue(receipt["held"])
        self.assertEqual(receipt["level"], "transmitted_only")
        self.assertEqual(after["readings"][-1]["states"]["result"], "RESULT_UNKNOWN")
        later = archive.inspect("bench", 10)
        self.assertTrue(any(e["kind"] == "ack" and e["release"] for e in later["trace"]))
        self.assertEqual(later["readings"][-1]["states"]["result"], "RESULT_UNKNOWN")
        self.assertEqual(after["services"], later["services"])
        self.assertTrue(all(s["outcome"] != "completed" for s in later["services"][-1:]))

    def test_damaged_or_missing_evidence_is_scoped(self):
        try:
            with (
                tempfile.TemporaryDirectory() as temp,
                patch.object(archive, "DATA", Path(temp) / "lost"),
            ):
                for raw in (None, b"{}"):
                    if raw:
                        archive.DATA.write_bytes(raw)
                    archive._load.cache_clear()
                    self.assertEqual(lab.overview()["cyd"], {"available": False})
                    self.assertTrue(lab.overview()["bed"]["steps"])
                    with self.assertRaises(ValueError):
                        archive.inspect("bench", 0)
        finally:
            archive._load.cache_clear()
        for view, step in (("other", 1), ("ha", True), ("bench", 1.0), ("bench", -1), ("ha", 22)):
            with self.assertRaises(ValueError):
                archive.inspect(view, step)
