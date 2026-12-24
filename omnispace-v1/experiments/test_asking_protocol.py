"""Observe physical reads across phases. Only independent pilots are used in tests."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from .asking import ledger, run
from .asking.population import PILOT, TEST, TEST_AUDIT


class AskingProtocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name) / "example"
        cls.reads = {}

        def monitor(action):
            previous = Path.read_bytes
            inputs = cls.root / "inputs"
            raw = []

            def inspect(path):
                if path.is_relative_to(inputs):
                    raw.append(path.relative_to(inputs).parts)
                return previous(path)

            with patch.object(Path, "read_bytes", inspect):
                run.execute(action, cls.root, True)
            cls.reads[action] = set((part, name) for _, part, name in raw)

        for action in ("seal", "dev", "lock", "plan", "evaluate", "verify"):
            monitor(action)

    def copy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(shutil.copytree(self.root, Path(tmp.name) / "copy"))

    def change(self, root, name):
        target = root / name
        target.chmod(0o600)
        target.write_bytes(b"{}")

    def test_no_physical_reads_of_future_outcomes_until_every_arm_is_fixed(self):
        for part in TEST:
            for slot in ("context.npz", "outcomes.npz"):
                for action in ("seal", "dev", "lock", "verify"):
                    self.assertNotIn((part, slot), self.reads[action])
                self.assertIn((part, slot), self.reads["evaluate"])
            self.assertIn((part, "context.npz"), self.reads["plan"])
            self.assertNotIn((part, "outcomes.npz"), self.reads["plan"])
        for part in TEST_AUDIT:
            self.assertIn((part, "outcomes.npz"), self.reads["plan"])
            for action in ("dev", "lock", "verify"):
                self.assertNotIn((part, "outcomes.npz"), self.reads[action])
        for data in self.reads.values():
            self.assertNotIn(("wait", "outcomes.npz"), data)

    def test_access_requires_verified_receipts_even_on_resume(self):
        study = ledger.Study(self.root, True)
        with self.assertRaises(ValueError):
            study.load(PILOT[0], "test_new")
        with self.assertRaises(ValueError):
            study.load(PILOT[0], "test_log_null", labels=True)
        with self.assertRaises(ValueError):
            study.load(PILOT[0], "wait", labels=True)
        with self.assertRaises(ValueError):
            study.score_access()
        run.authorize(study)
        with self.assertRaises(ValueError):
            study.load(PILOT[0], "test_new", labels=True)
        study.score_access()
        p = study.load(PILOT[0], "test_new")
        self.assertFalse(p.x.flags.writeable)

    def test_inconsistent_first_opening_is_blocked_before_evaluation(self):
        root = self.copy()
        self.change(root, "opened.json")
        study = ledger.Study(root, True)
        with self.assertRaises(ValueError):
            run.plan(study)

    def test_mutated_files_block_scoring(self):
        for name in (
            "selection.json",
            "dev/1109/model.json.gz",
            "plans/1259/test_new.npz",
            "plans/1109/checks.json",
            "inputs/1109/cal/outcomes.npz",
            "commitments.json",
        ):
            with self.subTest(name=name):
                root = self.copy()
                self.change(root, name)
                with self.assertRaises(ValueError):
                    run.plan(ledger.Study(root, True))

    def test_partially_scored_trial_resumes_identically_without_reselecting(self):
        root = self.copy()
        original = ledger.read(root / "completed.json")
        selection = ledger.fingerprint(root / "selection.json")
        (root / "completed.json").unlink()
        (root / "scores" / "1259" / "test_open.json.gz").unlink()
        run.evaluate(ledger.Study(root, True))
        self.assertEqual(ledger.read(root / "completed.json"), original)
        self.assertEqual(ledger.fingerprint(root / "selection.json"), selection)

    def test_changed_outcome_or_completed_summary_and_incompatible_protocol_are_rejected(self):
        root = self.copy()
        study = ledger.Study(root, True)
        run.plan(study)
        self.change(root, "inputs/1109/test_new/outcomes.npz")
        with self.assertRaises(ValueError):
            study.load(1109, "test_new", labels=True)
        with self.assertRaises(ValueError):
            ledger.Study(root, False)
        self.change(root, "scores/summary.json")
        with self.assertRaises(ValueError):
            run.verify(ledger.Study(root, True))

    def test_source_integrity_and_non_destructive_writes(self):
        root = self.copy()
        marker = root / "version.json"
        with self.assertRaises(ValueError):
            ledger.write(marker, {"version": "other"})
        self.assertEqual(json.loads(marker.read_text())["version"], 1)
        with patch.object(ledger, "SOURCES", ledger.SOURCES[:-1]), self.assertRaises(ValueError):
            ledger.Study(root, True)
        self.assertEqual(
            {f.name for f in (ledger.PROJECT / "experiments" / "asking").glob("*.py")},
            {Path(x).name for x in ledger.SOURCES if x.startswith("experiments/asking/")},
        )
