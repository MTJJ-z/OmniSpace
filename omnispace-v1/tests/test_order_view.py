import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from omni import order_archive as archive


class OrderView(unittest.TestCase):
    def test_blind_and_named_views_match_at_every_step(self):
        rows = json.loads(archive.DATA.read_bytes())["cases"]
        instruments = archive.overview()["instruments"]
        for r in rows:
            name = f"{instruments[r['key']]}-{r['profile']}-{r['cycle']}"
            for step in range(4):
                obs = archive.inspect(r["task"], step)
                self.assertEqual(obs, archive.inspect(name, step))
                self.assertEqual(obs["step"], step)
                self.assertEqual(obs["readings"], r["first"]["readings"])
                self.assertLessEqual(obs["confirmed"], obs["at"])
                for k in ("samples", "move", "key", "since"):
                    self.assertEqual(k in obs, step >= 1)
                for k in ("profile", "cycle", "first", "commands"):
                    self.assertEqual(k in obs, step >= 2)
                for k in ("refreshed", "follow"):
                    self.assertEqual(k in obs, step == 3)
                for s in obs.get("samples", []):
                    self.assertLessEqual(s["seen"], obs["at"])
                for c in obs.get("commands", []):
                    self.assertLessEqual(c["received"], obs["at"])
                if step < 2:
                    for label in ("result", "status", "count", "command", "order"):
                        self.assertNotIn(label, json.dumps(obs))
                elif step == 2:
                    self.assertLessEqual(obs["at"], r["refreshed"]["sampled"])
                else:
                    self.assertEqual(obs["commands"], r["commands"])
                    self.assertEqual(obs["at"], r["follow"]["verified"])

    def test_boundaries_and_immutable_cache(self):
        for key, step in (([], 1), ("B002", False), ("B001", 3.0), ("B121", 3), ("unit-echo-6", 0)):
            with self.assertRaises(ValueError):
                archive.inspect(key, step)
        archive.overview()["instruments"].clear()
        self.assertEqual(len(archive.overview()["instruments"]), 3)
        archive.inspect("B004", 3)["samples"].clear()
        self.assertTrue(archive.inspect("B004", 1)["samples"])
        with TemporaryDirectory() as tmp, patch.object(archive, "DATA", Path(tmp) / "broken.json"):
            archive._load.cache_clear()
            self.assertEqual(archive.overview(), {"available": False})
            archive.DATA.write_text("{}")
            with self.assertRaisesRegex(ValueError, "版本"):
                archive.inspect("B010", 1)
        self.assertTrue(archive.overview()["available"])
