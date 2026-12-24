import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from omni import ambient


class SignalArchive(unittest.TestCase):
    def test_every_cut_excludes_held_back_records_and_later_versions(self):
        log = json.loads(ambient.DATA.read_bytes())
        for idx, cut in enumerate(log["cuts"]):
            with self.subTest(cut=idx):
                room = ambient.inspect("room", idx)
                bench = ambient.inspect("bench", idx)
                self.assertEqual(
                    room["events"], [e for e in log["events"] if e["available"] <= cut["at"]]
                )
                self.assertEqual(room["events"], bench["events"])
                self.assertEqual(room["binding"], bench["binding"])
                self.assertEqual(room["binding"]["version"], cut["version"])
                self.assertNotIn("end", room["binding"])
                self.assertNotIn("outdated", room["binding"])
                self.assertEqual(len(room["rows"]), idx + 1)
                self.assertEqual(len(bench["rows"]), idx + 1)
                self.assertEqual(bench["rows"][-1]["audit"], cut["audit"])
                self.assertEqual(bench["rows"][-1]["proof"], cut["proof"])
                self.assertEqual(room["rows"][-1]["facts"], cut["facts"])
                for k in (
                    "audit",
                    "proof",
                    "group",
                    "action",
                    "commands",
                    "deletion",
                    "kitchen",
                    "manual",
                    "takeover",
                    "planned_at",
                ):
                    self.assertNotIn('"' + k + '"', json.dumps(room))
                self.assertNotIn("deletion", bench)
        self.assertNotIn("planned_at", json.dumps(ambient.inspect("bench", 46)))
        self.assertNotIn("reviewed", json.dumps(ambient.inspect("bench", 47)))
        self.assertNotIn('"cause"', json.dumps(ambient.inspect("bench", 49)))
        self.assertNotIn("water", ",".join(ambient.inspect("room", 35)["binding"]["requested"]))

    def test_boundaries_and_disposable_copies(self):
        for name, step in [
            ("bench", True),
            ("admin", 1),
            ("bench", 57),
            ("room", -1),
            ("withdrawal", 1),
        ]:
            with self.assertRaises(ValueError):
                ambient.inspect(name, step)
        probe = ambient.inspect("withdrawal", 0)
        self.assertEqual(set(probe), {"usage", "counts"})
        self.assertEqual(probe["counts"]["remaining"], 0)
        probe["counts"]["remaining"] = 1
        self.assertEqual(ambient.inspect("withdrawal", 0)["counts"]["remaining"], 0)
        view = ambient.inspect("bench", 48)
        view["rows"][-1]["audit"]["commands"] = 123
        view["events"].clear()
        again = ambient.inspect("bench", 48)
        self.assertTrue(again["events"])
        self.assertEqual(again["rows"][-1]["audit"]["commands"], 1)

    def test_absent_or_damaged_evidence_is_unavailable(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "trace.json"
            ambient._load.cache_clear()
            self.addCleanup(ambient._load.cache_clear)
            with patch.object(ambient, "DATA", f):
                for _ in range(2):
                    self.assertEqual(ambient.overview(), {"available": False})
                    with self.assertRaises(ValueError):
                        ambient.inspect("room", 0)
                    f.write_text("{}")
