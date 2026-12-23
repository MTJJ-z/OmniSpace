"""Read-only shadow estimates. The demo only uses the standard library."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from omni import rare, rare_panel, watching, week


class RarePanel(unittest.TestCase):
    def setUp(self):
        self.s = watching.new_state()
        self.home = {"replay": self.s}

    def current(self):
        return rare_panel.view(self.home)["current"]

    def test_holdout_summary_matches_slot_counts(self):
        view = rare_panel.view(self.home)
        self.assertTrue(view["available"])
        self.assertEqual(len(view["order"]), 10)
        self.assertEqual(view["choice"]["selected"], view["results"]["selected"])
        self.assertEqual(view["locked"]["selected"], view["results"]["selected"])
        for name in ("test_time", "test_unseen"):
            sample = view["results"][name]
            self.assertEqual(len(sample["cohorts"]), len(view["seeds"]))
            self.assertEqual(set(view["order"]), set(sample["overall"]))
            for key, r in sample["overall"].items():
                self.assertEqual(r["review"]["slots"] * 7, r["known"] + r["missing"])
                for mode in ("half", "review", "raw_half"):
                    t = r[mode]
                    self.assertEqual(t["slots"], t["tp"] + t["fp"] + t["missed_evidence"])
                    self.assertEqual(r["positives"], t["tp"] + t["fn"])
                    self.assertEqual(t["tp"], t["reopened_hits"] + t["uninterrupted_hits"])
                    self.assertEqual(sum(c[key][mode]["fp"] for c in sample["cohorts"]), t["fp"])
        view["choice"]["selected"] = "modified"
        self.assertNotEqual(rare_panel.view(self.home)["choice"]["selected"], "modified")

    def test_causal_quota_and_prediction(self):
        previous = {}
        weights = rare_panel._load()[1]
        for day in range(7):
            self.s.update(day=day, now=0)
            state = deepcopy(self.s)
            now = self.current()
            self.assertEqual(state, self.s)
            self.assertEqual(day + 1, len(now["nights"]))
            self.assertEqual("quiet", now["action"])
            x = week.inputs(self.s, day, 0)
            for name, line in now["rows"].items():
                cuts = line["openings"]
                self.assertEqual(cuts[:-1], previous.get(name, []))
                self.assertEqual(line["now"], rare.predict(weights[name], x))
                self.assertEqual(cuts[-1]["p"], line["now"])
                used = sum(c["review"] for c in cuts)
                self.assertLessEqual(used, 1)
                if day == 6:
                    self.assertEqual(used, 1)
                previous[name] = cuts
        self.s.update(day=7)
        self.assertEqual(self.current()["nights"], ["下周一"])

    def test_delayed_injection_does_not_replace_earlier_evidence(self):
        first = self.current()
        self.s.update(now=600)
        watching.act(self.s, "edit", {"heating": "off"})
        later = self.current()
        self.assertEqual(first["rows"]["compact"]["openings"], later["rows"]["compact"]["openings"])
        self.assertNotEqual(first["rows"]["compact"]["now"], later["rows"]["compact"]["now"])
        self.s.update(now=0)
        self.assertEqual(self.current(), first)
        self.s.update(mask="related")
        self.assertNotEqual(first["rows"]["persist"]["now"], self.current()["rows"]["persist"]["now"])
        self.s.update(fail=True)
        self.assertIsNone(self.current())
        self.assertIn("test_unseen", rare_panel.view(self.home)["results"])

    def test_corrupt_weights_cannot_replace_facts(self):
        baseline = deepcopy(self.s)
        with tempfile.TemporaryDirectory() as tmp:
            for k in ("catalogue.json", "summary.json.gz"):
                (Path(tmp) / k).write_bytes((rare_panel.DATA / k).read_bytes())
            (Path(tmp) / "models.json.gz").write_bytes(b"damaged")
            with patch.object(rare_panel, "DATA", Path(tmp)):
                rare_panel._load.cache_clear()
                self.assertEqual(rare_panel.view(self.home), {"available": False})
                self.assertEqual(baseline, self.s)
            rare_panel._load.cache_clear()
