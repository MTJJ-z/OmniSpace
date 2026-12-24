"""Local receipts, ordered opening, held-out labels and mutation sentinels."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from experiments.rooms import bench, design, holdout, ledger, selection
from experiments.rooms import families as f
from omni import room_channels as c


class Envelopes(unittest.TestCase):
    def test_prediction_replay_key_and_output_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "unit.npz"
            score = np.zeros((30, len(c.TASKS)))
            ledger.save_prediction(p, "weights-a", "a/time", {"main": score})
            bundle = ledger.prediction(p, "weights-a", "a/time", ("main",), len(score))
            self.assertFalse(bundle["main"].flags.writeable)
            for key, value, names, n in (
                ("weights-b", "a/time", ("main",), 30),
                ("weights-a", "b/time", ("main",), 30),
                ("weights-a", "a/time", ("main", "more"), 30),
                ("weights-a", "a/time", ("main",), 31),
            ):
                with self.assertRaises(ValueError):
                    ledger.prediction(p, key, value, names, n)
            with self.assertRaises(ValueError):
                ledger.save_prediction(p, "weights-a", "a/time", {"main": score + 1})
            with self.assertRaises(ValueError):
                ledger.prediction(p, "weights-a", "a/time", ("main",), len(score), "0" * 64)
            p2 = Path(tmp) / "invalid.npz"
            ledger.save_prediction(p2, "a", "b", {"main": score + 1.1})
            with self.assertRaises(ValueError):
                ledger.prediction(p2, "a", "b", ("main",), len(score))

    def test_retries_do_not_run_compute_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "scores.npz"
            v = np.ones((3, len(c.TASKS)))
            r = bench.forecast_file(
                p, "source", "key", ("first", "last"), 3, lambda k: v if k == "last" else v * 0.2
            )
            s = bench.forecast_file(
                p, "source", "key", ("first", "last"), 3, lambda k: self.fail("rewritten")
            )
            np.testing.assert_array_equal(s["first"], r["first"])
            self.assertFalse(np.array_equal(r["first"], r["last"]))

    def test_mutation_and_existing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "item.json"
            ledger.write(path, dict(sha256="wrong", value={"k": "v"}))
            with self.assertRaises(ValueError):
                ledger.verify_receipt(path)
            with self.assertRaises(ValueError):
                ledger.seal(root, True)


class Sealed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.lab = ledger.seal(cls.root, True)
        cls.seed = f.PILOT[0]

    def test_final_observations_and_labels_refused(self):
        for part in f.TEST:
            for access in (self.lab.view, self.lab.labels, self.lab._score):
                with self.assertRaises(PermissionError):
                    access(self.seed, part)
            with self.assertRaises(PermissionError):
                self.lab._view(self.seed, part, "main")
        with self.assertRaises(ValueError):
            self.lab.view(self.seed, "fit", "observed")
        with self.assertRaises(ValueError):
            self.lab.view(f.SEEDS[0], "fit")
        with self.assertRaises(ValueError):
            self.lab.view(self.seed, "fit", "../test_time/main")

    def test_heldout_partitions_not_read_during_development(self):
        original = ledger.arrays
        opened = []

        def trace(p, *a):
            opened.append(p.parent.name)
            return original(p, *a)

        with patch.object(ledger, "arrays", trace):
            for p in ledger.DEVELOP:
                x = self.lab.view(self.seed, p)
                y = self.lab.labels(self.seed, p)
                self.assertEqual(len(x), len(y))
                self.assertEqual(set(x.__dict__), {"x", "layout"})
            self.assertFalse(set(f.TEST) & set(opened))
        self.assertEqual(set(opened), set(ledger.DEVELOP))

    def test_reject_pilot_as_full_and_source_changes(self):
        with self.assertRaises(ValueError):
            ledger.Study(self.root, False)
        with patch.object(ledger, "SOURCES", ledger.SOURCES[:-1]):
            with self.assertRaises(ValueError):
                ledger.Study(self.root, True)
        self.assertEqual(self.lab.id, ledger.seal(self.root, True).id)

    def test_plan_and_score_require_lock(self):
        with self.assertRaises(PermissionError):
            holdout.plan(self.lab)
        with self.assertRaises(PermissionError):
            holdout.evaluate(self.lab)
        with self.assertRaises(PermissionError):
            selection.locked(self.lab)
        self.assertFalse((self.root / "opened.json").exists())

    def test_all_arms_and_masks_are_planned(self):
        decision = {"choice": "persist", "graph": "entity_gate"}
        self.assertEqual(len(design.ARMS), 17)
        required = holdout.expected(self.lab)
        self.assertEqual(len(required), len(self.lab.seeds) * len(f.TEST) * (len(design.ARMS) + 1))
        for arm in design.ARMS:
            cases = design.final_cases(arm, decision)
            self.assertTrue({"main", "shifted", "cycling"}.issubset(cases))
            self.assertEqual(len(set(cases)), len(cases))
        self.assertEqual(len(design.ablations()), 23)

    def test_validation_prediction_swap_is_rejected_before_lock(self):
        seed = self.seed
        part = "valid_new"
        labels = self.lab.labels(seed, part)
        out = self.root / "development" / str(seed) / part / "mean.npz"
        authority = "model-digest"
        group = ledger.stamp(dict(authority=self.lab.id, model=authority))
        key = f"{seed}/{part}/persist"
        values = {tag: np.zeros_like(labels.y) for tag in design.validation_cases("persist")}
        ledger.save_prediction(out, group, key, values)
        with patch.object(bench, "cost_key", return_value=authority):
            with self.assertRaisesRegex(ValueError, "预测不属于"):
                bench.evidence(self.lab, seed, labels, part, "mean")

    def test_prevent_wrong_seed_and_missing_manifest(self):
        with self.assertRaises(ValueError):
            self.lab.labels(True, "calibrate")
        with self.assertRaises(ValueError):
            self.lab._score(self.seed, "not-a-panel")
        changed = self.lab.data.copy()
        dev = next(k for k in changed if "/valid_new/" in k)
        changed[dev] = "0" * 64
        with patch.object(self.lab, "data", changed):
            with self.assertRaisesRegex(ValueError, "分区校验失败"):
                self.lab.check_sealed(ledger.DEVELOP)

    def test_last_broken_batch_prevents_opening_first_label(self):
        from contextlib import ExitStack

        decision = dict(choice="mean", graph="entity_gate", sealed=self.lab.id)
        record = dict(selection="locked", files=dict.fromkeys(holdout.expected(self.lab)))
        seen = []
        z = np.zeros((2, len(c.TASKS)))

        def swap(study, _decision, _record, seed, part, arm):
            seen.append(f"{seed}/{part}/{arm}.npz")
            if len(seen) == len(record["files"]):
                raise ValueError("末批不一致")
            return {"main": z, "base": z, "shifted": z}

        with ExitStack() as stack:
            for obj, method, value in (
                (selection, "locked", decision),
                (holdout, "files", record["files"]),
                (holdout, "fingerprint", "locked"),
                (holdout, "verify_receipt", record),
                (Path, "is_file", True),
                (self.lab, "check_sealed", None),
            ):
                stack.enter_context(patch.object(obj, method, return_value=value))
            stack.enter_context(patch.object(holdout, "forecast", side_effect=swap))
            gate = stack.enter_context(patch.object(holdout, "receipt"))
            read = stack.enter_context(patch.object(self.lab, "_score"))
            with self.assertRaisesRegex(ValueError, "末批不一致"):
                holdout.evaluate(self.lab)
            self.assertEqual(set(seen), holdout.expected(self.lab))
            gate.assert_not_called()
            read.assert_not_called()

    def test_no_score_report_can_replace_a_batch(self):
        report = {"lab": "ordinary"}
        with self.assertRaises(PermissionError):
            holdout.ready(self.lab, report)
        gate = self.root / "opened.json"
        self.assertFalse(gate.exists())
