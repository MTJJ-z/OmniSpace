"""Exercise publication, rollback and a concurrent topology change with real SQLite."""

import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import patch

from omni.h07 import HEATER, START, sample
from tests.test_capture import HEAT, Harness


class Publication(Harness):
    def test_new_binding_while_items_are_pending(self):
        w = self.collect()
        w.bind(self.g, START - 10)
        self.now = START + 4
        rows = [sample(self.g, HEAT, False, START + i, event=f"e{i}") for i in range(5)]
        for row in rows:
            self.assertTrue(w.offer(row))
        # A second handle learns about a registry change before this consumer drains.
        other = self.collect()
        next_graph = replace(self.g, version=2)
        other.bind(next_graph, START + 3)
        self.assertEqual(w.flush(), 3)
        reader = self.read()
        self.assertEqual(
            [r["sample"]["event_id"] for r in reader.evidence(self.now)], ["e0", "e1", "e2"]
        )
        self.assertFalse(reader.live(START + 2).fact(HEATER, "heating").value)
        self.assertIsNone(reader.live(self.now).fact(HEATER, "heating").value)
        gaps = reader.live(self.now).gaps
        self.assertEqual(sum(g["count"] for g in gaps), 2)
        self.assertEqual({g["reason"] for g in gaps}, {"identity"})
        self.assertFalse(w.messages)
        self.assertEqual(w.flush(), 0)
        self.assertEqual(reader.live(self.now).gaps, gaps)
        with self.assertRaises(PermissionError):
            w.ingest(rows[-1])
        self.now += 1
        self.assertTrue(w.offer(sample(next_graph, HEAT, True, self.now)))
        self.assertEqual(w.flush(), 1)
        self.assertIs(reader.live(self.now).fact(HEATER, "heating").value, True)

    def fail_write(self, w):
        self.now += 3
        for i in range(3):
            ok = w.offer(sample(self.g, HEAT, i == 0, START + i, event=f"r{i}"))
            self.assertEqual(ok, i < 2)
        # Trigger an actual transaction rollback after one INSERT, without patching flush.
        w.db.execute("""
            CREATE TEMP TRIGGER stop_second BEFORE INSERT ON events
            WHEN NEW.kind='sample' AND json_extract(NEW.data,'$.sample.event_id')='r1'
            BEGIN SELECT RAISE(ABORT,'forced rollback'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "forced rollback"):
            w.flush()
        w.db.execute("DROP TRIGGER stop_second")
        self.assertEqual(self.read().evidence(self.now), [])

    def test_rollback_then_retry_preserves_samples_and_exact_loss(self):
        w = self.collect(capacity=2)
        w.bind(self.g, START - 1)
        self.fail_write(w)
        self.assertEqual(w.flush(), 2)
        self.assertEqual(w.flush(), 0)
        r = self.read()
        self.assertEqual(len(r.evidence(self.now)), 2)
        self.assertEqual(
            r.live(self.now).gaps,
            ({"from": START + 2, "until": START + 2, "count": 1, "reason": "backlog"},),
        )

    def test_withdrawal_after_rollback_discards_all_pending_material(self):
        w = self.collect(capacity=2)
        w.bind(self.g, START - 1)
        self.fail_write(w)
        self.collect().revoke()
        with self.assertRaises(PermissionError):
            w.flush()
        self.assertFalse(w.messages or w.dropped or w.graphs or w._pending_loss)
        self.assertEqual(w.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)

    def test_producer_during_uncommitted_batch_cannot_be_lost(self):
        w = self.collect(capacity=3)
        w.bind(self.g, START - 1)
        self.now += 2
        a = sample(self.g, HEAT, True, START, event="a")
        b = sample(self.g, HEAT, False, START + 1, event="b")
        self.assertTrue(w.offer(a))
        save = w.ingest

        def ingest(s, **kw):
            with ThreadPoolExecutor(max_workers=1) as pool:
                self.assertTrue(pool.submit(w.offer, b).result(timeout=4))
            return save(s, **kw)

        with patch.object(w, "ingest", ingest):
            self.assertEqual(w.flush(), 1)
        r = self.read()
        self.assertEqual([e["sample"]["event_id"] for e in r.evidence(self.now)], ["a"])
        self.assertEqual(w.flush(), 1)
        self.assertEqual([e["sample"]["event_id"] for e in r.evidence(self.now)], ["a", "b"])

    def test_overflow_during_commit_is_a_separate_interval(self):
        w = self.collect(capacity=1)
        w.bind(self.g, START - 5)
        self.now += 4
        self.assertTrue(w.offer(sample(self.g, HEAT, True, START)))
        self.assertFalse(w.offer(sample(self.g, HEAT, False, START + 1)))
        save = w.ingest

        def ingest(s, **kw):
            self.assertFalse(w.offer(sample(self.g, HEAT, True, START + 3)))
            return save(s, **kw)

        with patch.object(w, "ingest", ingest):
            self.assertEqual(w.flush(), 1)
        self.assertEqual(w.flush(), 0)
        self.assertEqual(w.flush(), 0)
        gaps = self.read().live(self.now).gaps
        self.assertEqual(
            [(g["from"] - START, g["until"] - START, g["count"]) for g in gaps], [(1, 1, 1), (3, 3, 1)]
        )

    def test_rollback_with_additional_overflows_preserves_total(self):
        w = self.collect(capacity=2)
        w.bind(self.g, START - 1)
        self.fail_write(w)
        self.assertFalse(w.offer(sample(self.g, HEAT, True, self.now)))
        self.assertEqual(w.flush(), 2)
        self.assertEqual(w.flush(), 0)
        self.assertEqual(
            self.read().live(self.now).gaps,
            ({"from": START + 2, "until": START + 3, "count": 2, "reason": "backlog"},),
        )

    def test_consent_changes_after_commit_before_release(self):
        w = self.collect()
        w.bind(self.g, START - 1)
        self.now += 2
        w.offer(sample(self.g, HEAT, True, START))
        other = self.collect()
        save = w._persist_batch

        def regrant():
            result = save()
            other.revoke("state")
            self.assertTrue(w.offer(sample(self.g, HEAT, False, START + 1)))
            return result

        with patch.object(w, "_persist_batch", regrant):
            self.assertEqual(w.flush(), 1)
        self.assertEqual(w.flush(), 1)
        self.assertEqual(len(self.read().evidence(self.now)), 2)
        with self.assertRaises(PermissionError):
            self.read("state")

    def test_queued_registry_is_detached_from_caller(self):
        w = self.collect()
        w.bind(self.g, START)
        a = sample(self.g, HEAT, True, START)
        mutable = list(a.registry)
        self.assertTrue(w.offer(replace(a, registry=mutable)))
        mutable[-1] = "no-longer-the-same"
        self.assertEqual(w.flush(), 1)
        self.assertEqual(self.read().evidence(self.now)[0]["sample"]["registry"], list(a.registry))

    def test_failed_commit_has_no_permanent_side_effect_on_queue(self):
        w = self.collect()
        w.bind(self.g, START)
        w.offer(sample(self.g, HEAT, True, START))
        # A deferred constraint rolls back at COMMIT after all application code has run.
        w.db.executescript("""
            CREATE TABLE failed(owner TEXT REFERENCES grants(id) DEFERRABLE INITIALLY DEFERRED);
            CREATE TRIGGER stop_commit AFTER INSERT ON events WHEN NEW.kind='sample'
              BEGIN INSERT INTO failed VALUES('no-such-owner'); END;""")
        with self.assertRaises(sqlite3.IntegrityError):
            w.flush()
        w.db.execute("DROP TRIGGER stop_commit")
        self.assertEqual(self.read().evidence(self.now), [])
        self.assertEqual(w.flush(), 1)
        self.assertEqual(len(self.read().evidence(self.now)), 1)


if __name__ == "__main__":
    unittest.main()
