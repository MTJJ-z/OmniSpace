"""Official export, independent gallery, directed ablation and isolated fallback."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from omni import room_archive as console
from omni import room_channels as c
from omni import room_graph as g


class Research(unittest.TestCase):
    def setUp(self):
        self.data = console.ACTIVE
        self.menu = self.data.menu()

    def play(self, **kw):
        spec = dict(
            mode="play",
            index="1",
            case="main",
            task="on10s",
            arm=self.menu["graph"],
            cut="meter",
            edit="full",
        )
        return self.data.play(**(spec | kw))

    def test_records_are_bound_to_parameter_version(self):
        if self.data.base == console.DATA:
            self.assertFalse(self.menu["pilot"])
            self.assertEqual(self.menu["first_seed"], 2423)
            report = self.data.read("report")
            timing = self.data.timings()
            self.assertEqual(
                timing["checked"], 5 * 5 * (96 + 8) * (17 + int(timing["shadow"] is not None))
            )
            self.assertEqual(report["selection"]["graph"], timing["graph"])
            self.assertEqual(report["selection"]["shadow"]["disabled"], timing["shadow_cut"])
            self.assertTrue(all(t["max_abs"] <= 1e-5 for t in timing["arms"].values()))
        self.assertEqual(self.menu["gallery_seed"], 10631)
        self.assertEqual(
            (len(self.menu["arms"]), len(self.menu["graphs"]), self.menu["rows"]), (17, 10, 16)
        )
        self.assertEqual(self.menu["cuts"], list(g.CUTS))
        self.assertNotIn(self.menu["gallery_seed"], self.data.read("report")["seeds"])
        self.assertTrue(self.data.read("report")["synthetic"])
        self.assertNotIn("files", self.menu)
        parity = self.data.route(["parity"])
        self.assertEqual(parity["probabilities"], 170640)
        self.assertEqual(parity["cells"], 74008788)
        self.assertLess(parity["max_abs"], 1e-5)
        self.assertLess(parity["weight_max_abs"], 1e-5)
        for k in self.menu["arms"]:
            self.assertEqual(self.data.read("model-" + k)["seed"], self.menu["first_seed"])
        with self.assertRaises(ValueError):
            console.Archive(self.data.base, self.data.checksum, not self.data.pilot).catalog()

    def test_content_mismatch_and_directory_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            payload = (self.data.base / "manifest.json").read_bytes()
            root = Path(d)
            (root / "manifest.json").write_bytes(payload + b" ")
            with self.assertRaisesRegex(ValueError, "校验失败"):
                console.Archive(root, self.data.checksum).catalog()
            item = root / "test.json"
            item.write_bytes(b"{ }")
            with self.assertRaises(ValueError):
                console.checked(item, hashlib.sha256(b"{}").hexdigest())
        for name in ("../secrets", "outcomes.json", "parameters", "../observed"):
            with self.assertRaises(ValueError):
                self.data.read(name)

    def test_only_requested_outcome_is_in_reply(self):
        seen = []
        old = console.Archive.read

        def logged(this, key):
            seen.append(key)
            return old(this, key)

        with patch.object(console.Archive, "read", logged):
            p = self.play()
            self.assertNotIn("observed", p)
            self.assertFalse({"report", "outcomes"}.intersection(seen))
            self.assertTrue(all(tuple(r) == c.TASKS[1:] for r in p["scores"].values()))
            seen.clear()
            v = self.play(mode="check")
            self.assertEqual(seen[-1], "outcomes")
        self.assertEqual(v.pop("observed"), 1)
        self.assertEqual(v, p)
        self.assertIsNone(self.play(mode="check", task="on2h")["observed"])
        with self.assertRaises(ValueError):
            self.play(mode="check", edit="empty")

    def test_typical_censors_log_values_and_quality_for_both_rooms(self):
        p = self.play(task="typical")
        self.assertTrue(all(p["rows"][j] is None for j in c.MASKED))
        for k, row in p["scores"].items():
            self.assertEqual(set(row), {"typical"}, k)
        for case in ("shifted", "no_meter"):
            q = self.play(case=case, task="typical")
            for field in ("scores", "graph", "masked", "graph_after", "rows"):
                self.assertEqual(p[field], q[field], field)
        for edit in ("off", "unknown", "low", "high"):
            with self.assertRaises(ValueError):
                self.play(task="typical", edit=edit)

    def test_restore_after_edits_and_moves_is_exact(self):
        raw = self.play()
        first = raw["scores"]
        raw["rows"][8][-1][0] = "modified"
        sample = self.play()
        self.assertNotEqual(raw["rows"], sample["rows"])
        self.assertEqual(first, sample["scores"])
        probes = [
            dict(arm="object_gate", case="move"),
            dict(case="blackout", edit="occupied"),
            dict(edit="high"),
            dict(arm="entity_weight", cut="all"),
            dict(case="no_history"),
        ]
        with ThreadPoolExecutor(max_workers=3) as pool:
            alt = list(pool.map(lambda kw: self.play(**kw), probes))
        self.assertNotEqual(alt[2]["scores"], first)
        self.assertTrue(all(row["graph"] for row in alt))
        self.assertEqual(alt[1]["rows"][7][-1], [1, 0, c.OK])
        self.assertEqual(alt[1]["rows"][0][-1], [None, None, c.OFFLINE])
        self.assertEqual(alt[2]["rows"][4][-1], [1680, 0, c.OK])
        self.assertEqual(alt[3]["graph_after"]["edges"], 0)
        self.assertEqual(self.play(), sample)

    def test_same_snapshot_in_both_units(self):
        e = self.play(arm="entity_gate")
        o = self.play(arm="object_gate")
        self.assertEqual(e["rows"], o["rows"])
        self.assertEqual(e["scores"], o["scores"])
        self.assertEqual(e["graph"]["edges"], 506)
        self.assertLess(o["graph"]["edges"], 506)
        for page in (e, o):
            base, cut = page["graph"], page["graph_after"]
            self.assertEqual(base["edges"] - cut["edges"], 1)
            j = next(i for i, slots in enumerate(base["nodes"]) if 4 in slots)
            self.assertEqual(cut["links"][0][j], -1)
            self.assertGreaterEqual(cut["links"][j][0], 0)
            for layer in cut["weights"]:
                self.assertEqual(layer[0][j], 0)
                self.assertAlmostEqual(sum(layer[0]), 1.0, 6)

    def test_one_corrupt_model_does_not_synthesize_a_probability(self):
        original = console.Archive.read

        def broken(this, key):
            if key == "model-object_gate":
                raise ValueError("校验失败")
            return original(this, key)

        with patch.object(console.Archive, "read", broken):
            altered = self.play(arm="object_gate")
        self.assertIsNone(altered["scores"]["object_gate"])
        self.assertIsNone(altered["masked"])
        self.assertIsNone(altered["graph"])
        self.assertIsNone(altered["graph_after"])
        self.assertIsNotNone(altered["scores"]["persist"])

    def test_scoring_only_data_and_cost(self):
        for part in console.PARTS:
            r = self.data.route(["masks", part])
            self.assertIn("stale_map", r["diagnostics"]["trees"])
            self.assertEqual(set(r["ablations"]), {"base", *g.CUTS})
            for load in console.LOADS:
                s = self.data.route(["results", part, load])
                self.assertEqual(set(s["results"]), set(self.menu["arms"]))
                for key in ("choice", "graph"):
                    for a in c.TASKS:
                        row = s["results"][s["selection"][key]]["all"]["tasks"][a]
                        self.assertEqual(row["n"] + row["missing"], s["nights"])
                        review = row["review"]
                        self.assertAlmostEqual(
                            review["slots"], sum(review[k] for k in ("hit", "unknown", "false_alarm"))
                        )
            self.assertNotIn("outcomes", json.dumps(s))
            self.assertNotIn("model-", json.dumps(r))

    def test_known_paths_only(self):
        for k, bad in dict(
            mode="score",
            index="01",
            case="stale_map",
            task="what",
            arm="trees",
            cut="hidden",
            edit="send",
        ).items():
            with self.assertRaises(ValueError):
                self.play(**{k: bad})
        for path in (
            "../outcomes",
            "masks/test",
            "results/valid_new/shifted",
            "results/test_new/varied",
            "outcomes",
            "weights/mean",
        ):
            with self.assertRaises(ValueError):
                self.data.route(path.split("/"))
