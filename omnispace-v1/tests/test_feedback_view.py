import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from omni import feedback_archive as archive


class FeedbackView(unittest.TestCase):
    def test_selection_does_not_preload_outcomes_or_links(self):
        meta = archive.overview()
        self.assertTrue(meta["available"])
        self.assertEqual(len(meta["choices"]), 28)
        self.assertNotIn("B001", json.dumps(meta))
        for k in ("reviews", "commands", "ended", "result", "steps", "cases", "notices", "rows"):
            self.assertNotIn(k, meta)
        meta["choices"].clear()
        self.assertEqual(len(archive.overview()["choices"]), 28)

    def test_each_step_only_exposes_past_values(self):
        rows = json.loads(archive.DATA.read_bytes())["cases"]
        for row in rows:
            name = row["name"]
            last = len(row["events"]) + 1
            for i in range(last + 1):
                v = archive.inspect(name, i)
                self.assertEqual(v, archive.inspect(row["task"]["id"], i))
                self.assertEqual(v["events"], row["events"][:i])
                for group in ("reviews", "controls", "commands", "notices"):
                    field = "received" if group == "commands" else "at"
                    self.assertEqual(v[group], [x for x in row[group] if i and x[field] <= v["at"]])
                self.assertEqual("deadline" in v, bool(v["commands"]))
                for k in ("condition", "name", "channel", "result", "ended", "closure", "cross_task"):
                    self.assertEqual(k in v, i == last)
                if i == last:
                    self.assertEqual(v["result"], row["result"])
                if i == 0:
                    self.assertEqual(v["at"], row["started"])
                    self.assertNotIn("proof", v)
                v["snapshot"].clear()
            with self.assertRaises(ValueError):
                archive.inspect(name, last + 1)
        self.assertTrue(archive.inspect("B001", 0)["snapshot"])

    def test_explicit_compare_cannot_contaminate_replay(self):
        first = archive.inspect("late_temp", 1)
        comparison = archive.inspect("compare", 0)
        self.assertEqual(len(comparison["rows"]), 15)
        for row in comparison["rows"]:
            self.assertEqual(row["after"]["case"], row["before"]["case"])
            self.assertEqual(row["name"], row["after"]["case"])
            self.assertEqual(row["reference"] == "done", row["after"]["result"] == "done")
        comparison["rows"].clear()
        self.assertEqual(archive.inspect("late_temp", 1), first)
        self.assertTrue(archive.inspect("compare", 0)["rows"])
        for key, step in (
            ("compare", 1),
            ("compare", False),
            ([], 0),
            ("B002", False),
            ("B001", -1),
            ("B029", 0),
        ):
            with self.assertRaises(ValueError):
                archive.inspect(key, step)

    def test_missing_archive_does_not_enable_fallback_answers(self):
        with TemporaryDirectory() as d:
            f = Path(d) / "bad.json"
            with patch.object(archive, "PAIRS", f):
                with self.assertRaises(ValueError):
                    archive.inspect("compare", 0)
                self.assertEqual(archive.inspect("valid", 0)["kind"], "decision")
            with patch.object(archive, "DATA", f):
                archive._load.cache_clear()
                self.assertEqual(archive.overview(), {"available": False})
                f.write_text("{}")
                with self.assertRaisesRegex(ValueError, "版本"):
                    archive.inspect("valid", 0)
        self.assertTrue(archive.overview()["available"])
