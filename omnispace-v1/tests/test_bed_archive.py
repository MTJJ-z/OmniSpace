import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from omni import bed_archive as archive
from tools.verify_bed import verify


class BedArchive(unittest.TestCase):
    def setUp(self):
        self.report = archive.overview()

    def test_verified_release(self):
        stats = verify(archive.DATA.read_bytes())
        self.assertEqual(stats["sha256"], self.report["sha256"])
        self.assertEqual(stats["cases"], len(self.report["steps"]))
        self.assertEqual(stats["issued"], 13)
        self.assertEqual(stats["restart"], 0)
        self.assertEqual(stats["local_only"], 9)
        self.assertNotIn("cases", self.report)

    def test_no_future_feedback_controls_or_outcome(self):
        for name, steps in self.report["steps"].items():
            whole = archive.inspect(name, steps - 1)
            for idx in range(steps):
                cut = archive.inspect(name, idx)
                self.assertEqual(cut["points"], whole["points"][: idx + 1])
                for key in ("events", "controls", "reviews", "notices", "commands"):
                    prior = cut[key]
                    if idx == 0:
                        self.assertEqual(prior, [])
                    self.assertEqual(prior, whole[key][: len(prior)])
                    for e in prior:
                        if "at" not in e and "received" not in e:
                            self.assertEqual(idx, steps - 1)
                        self.assertLessEqual(e.get("at", e.get("received", 0)), cut["at"])
                if idx < steps - 1:
                    for key in ("result", "ended", "reader_denials", "mutated_fields"):
                        self.assertNotIn(key, cut)
                if not cut["commands"]:
                    self.assertNotIn("deadline", cut)
            with self.assertRaises(ValueError):
                archive.inspect(name, steps)
        for key, step in (("unknown-case", 1), ("auto", False), ("auto", -1)):
            with self.assertRaises(ValueError):
                archive.inspect(key, step)

    def test_late_reports_stay_on_the_bench(self):
        count = self.report["steps"]["late_reply"]
        for step in range(count):
            row = archive.inspect("late_reply", step)
            self.assertEqual("closure" in row, step == count - 1)
            self.assertEqual("bench_late" in row, step >= count - 2)
            if "bench_late" in row:
                self.assertEqual(row["events"][-1]["states"], {})
                self.assertTrue(all(x["seen"] <= row["at"] for x in row["bench_late"].values()))
                row["bench_late"].clear()
        self.assertTrue(archive.inspect("late_reply", count - 1)["bench_late"])
        with TemporaryDirectory() as tmp, patch.object(archive, "DATA", Path(tmp) / "bad.json"):
            archive._load.cache_clear()
            archive.DATA.write_text("{}")
            self.assertEqual(archive.overview(), {"available": False})
            with self.assertRaises(ValueError):
                archive.inspect("auto", 0)
        self.assertTrue(archive.overview()["available"])

    def test_reject_untrusted_or_mislabeled_reports(self):
        for mode in (
            "fast",
            "duplicate",
            "ac",
            "changed_source",
            "replay",
            "corrupt_time",
            "overclaim",
            "misdated",
            "early_confirmation",
            "short_window",
            "earlier_epoch",
            "late_sample",
            "current_after_move",
            "repeated_data",
            "after_close",
            "unsealed",
            "early_late_reply",
            "late_leak",
        ):
            with self.subTest(mode=mode):
                report = json.loads(archive.DATA.read_bytes())
                cases = {c["name"]: c for c in report["cases"]}
                normal = cases["auto"]
                if mode == "fast":
                    report["tracking_seconds"] = 5
                elif mode == "duplicate":
                    normal["commands"] *= 2
                elif mode == "ac":
                    normal["events"][2]["status"]["matched"] = False
                elif mode == "changed_source":
                    normal["events"][-1]["states"]["sensor.omni_bed_meter"]["device"] = "wrong"
                elif mode == "replay":
                    report["restart"]["old_replayed"] = 1
                elif mode == "corrupt_time":
                    normal["events"][1]["at"] = normal["started"] - 1
                elif mode == "early_confirmation":
                    t = cases["timeout"]
                    t["controls"][-1]["at"] = t["started"] + 59.99
                elif mode == "short_window":
                    cases["timeout"]["read_at"] = cases["timeout"]["started"] + 0.98
                elif mode == "misdated":
                    e = cases["late_reply"]["events"][-1]
                    e["source_at"] = e["at"]
                elif mode == "earlier_epoch":
                    sent = next(r for r in normal["reviews"] if r["result"] == "sent")
                    sent["binding_since"] = sent["at"]
                elif mode == "late_sample":
                    sent = next(r for r in normal["reviews"] if r["result"] == "sent")
                    sent["order"]["sensor.omni_bed_meter"]["status"] = "late"
                elif mode == "current_after_move":
                    cases["move_return"]["reviews"][0]["order"]["climate.omni_bed_unit"]["status"] = (
                        "current"
                    )
                elif mode == "repeated_data":
                    normal["reviews"][1]["readings"] = {}
                elif mode == "after_close":
                    normal["closure"]["after"]["states"] = {}
                elif mode == "unsealed":
                    normal["closure"]["seal"]["result"] = "not_current"
                elif mode == "early_late_reply":
                    late = cases["late_reply"]
                    late["bench_late"]["climate.omni_bed_unit"]["sampled"] = late["deadline"]
                elif mode == "late_leak":
                    late = cases["late_reply"]
                    late["events"][-1]["states"] = late["bench_late"]
                elif mode == "overclaim":
                    cases["temperature_only"]["result"] = "done"
                with self.assertRaises(AssertionError):
                    verify(json.dumps(report).encode())
