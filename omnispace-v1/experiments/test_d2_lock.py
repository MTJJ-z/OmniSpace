"""Exercise the typed reads and resume protocol on disposable pilot files."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.asking.ledger import files, read
from experiments.d2 import ledger, run
from experiments.d2.population import PILOT, TEST


class Locked(unittest.TestCase):
    def test_typed_reads_do_not_open_final_outcomes_early(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            first = PILOT[0]
            target = TEST[0]
            study = ledger.seal(base, True)
            with self.assertRaises(ValueError):
                ledger.Study(base, False)
            with self.assertRaises((FileNotFoundError, ValueError)):
                run.execute("commit", base, True)
            with patch.object(ledger, "arrays", side_effect=AssertionError("越权打开")):
                for key in ("context", "log", "truth"):
                    with self.assertRaises(ValueError):
                        study.load(first, target, key)
                with self.assertRaises(ValueError):
                    study.load(first, "train", "truth")
            # No result file is deserialized or fingerprinted early. The
            # simulation seals these files once during generation.
            loads = []
            original = ledger.arrays

            def spy(path, expected):
                loads.append((path.parent.name, path.name))
                return original(path, expected)

            with patch.object(ledger, "arrays", side_effect=spy):
                run.execute("fit", base, True)
                self.assertFalse([v for v in loads if v[0] in TEST])
                run.execute("commit", base, True)
                self.assertEqual({name for part, name in loads if part in TEST}, {"context.npz"})
                run.execute("evaluate", base, True)
                self.assertNotIn("truth.npz", [name for _, name in loads])
            self.assertTrue((base / "observed.json").is_file())
            self.assertFalse((base / "oracle.json").is_file())
            study.authorize("evaluate")
            with self.assertRaises(ValueError):
                study.load(first, target, "truth")
            run.execute("unseal", base, True)
            initial = files(base)
            self.assertEqual(len(read(base / "selection.json")["diagnostics"]), 10)
            run.execute("all", base, True)
            self.assertEqual(initial, files(base))
            # Deliberately invalidate one of our own temporary files only.
            model = base / f"models/{first}.json.gz"
            model.chmod(0o600)
            model.write_bytes(b"unrelated")
            with self.assertRaises(ValueError):
                run.execute("evaluate", base, True)
            with self.assertRaises(ValueError):
                run.execute("verify", base, True)

    def test_notebook_cannot_reuse_someone_elses_directory(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            example = base / "pre-existing"
            example.write_bytes(b"existing")
            with self.assertRaises(ValueError):
                ledger.seal(base, True)
            self.assertEqual(list(base.iterdir()), [example])
            self.assertEqual(example.read_bytes(), b"existing")

    def test_context_hash_checked_before_loading(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            study = ledger.seal(base, True)
            path = ledger.partition(base, PILOT[0], "train", "context")
            path.chmod(0o600)
            path.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "分区"):
                study.load(PILOT[0], "train", "context")
            with self.assertRaises(ValueError):
                study.finish("commit")
