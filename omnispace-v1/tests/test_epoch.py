"""No physical source or epoch can be created solely by a cache update."""

import sqlite3
import unittest
from dataclasses import replace
from unittest.mock import patch

from omni.h07 import START, sample
from tests.test_capture import HEAT, Harness


class Epoch(Harness):
    def test_commit_failure_does_not_admit_a_phantom_epoch(self):
        w = self.collect()
        w.bind(self.g, START - 10)
        new = replace(self.g, version=2)
        w.db.executescript("""
            CREATE TABLE broken(owner TEXT REFERENCES grants(id) DEFERRABLE INITIALLY DEFERRED);
            CREATE TRIGGER stop_commit AFTER INSERT ON events WHEN NEW.kind='topology'
              BEGIN INSERT INTO broken VALUES('absent'); END;""")
        with self.assertRaises(sqlite3.IntegrityError):
            w.bind(new, START)
        w.db.execute("DROP TRIGGER stop_commit")
        r = self.read()
        self.assertEqual(r.live(START).graph.version, 1)
        for accept in (w.offer, w.ingest):
            with self.assertRaises(PermissionError):
                accept(sample(new, HEAT, True, START))
        self.assertEqual(r.evidence(START), [])
        w.bind(new, START)
        self.assertEqual(r.live(START).graph.version, 2)
        self.assertTrue(w.ingest(sample(new, HEAT, True, START)))

    def test_disappearance_is_not_permission_to_recycle_a_source(self):
        w = self.collect()
        w.bind(self.g, START - 10)
        less = tuple(b for b in self.g.bindings if b.entity != HEAT)
        w.bind(replace(self.g, version=2, bindings=less), START - 4)
        next_epoch = replace(self.g, version=3)
        different = tuple(replace(b, uid="other") if b.entity == HEAT else b for b in self.g.bindings)
        with self.assertRaises(ValueError):
            w.bind(replace(next_epoch, bindings=different), START)
        w.bind(next_epoch, START)
        self.assertTrue(w.ingest(sample(next_epoch, HEAT, True, START)))

    def test_multiple_channels_for_one_slot_can_survive_an_epoch(self):
        extra = replace(self.g.lookup(HEAT), uid="aux", entity="switch.aux", lineage="aux")
        grant = replace(self.grant, channels=self.grant.channels + (extra.address,))
        w = self.collect(grant)
        one = replace(self.g, bindings=(*self.g.bindings, extra))
        w.bind(one, START - 10)
        two = replace(one, version=2, bindings=tuple(reversed(one.bindings)))
        w.bind(two, START)
        self.assertEqual(self.read().live(START).graph.version, 2)

    def test_withdraw_after_commit_cannot_repopulate_cache(self):
        w = self.collect()
        other = self.collect()
        store = w._store_binding

        def revoke(*args):
            result = store(*args)
            other.revoke()
            return result

        with patch.object(w, "_store_binding", revoke):
            w.bind(self.g, START)
        self.assertFalse(w.graphs)
        with self.assertRaises(PermissionError):
            w.offer(sample(self.g, HEAT, True, START))

    def test_nested_publications_cannot_acknowledge_outside_commit(self):
        w = self.collect()
        w.bind(self.g, START - 1)
        w.offer(sample(self.g, HEAT, True, START))
        w.db.execute("BEGIN")
        try:
            with self.assertRaises(RuntimeError):
                w.flush()
            with self.assertRaises(RuntimeError):
                w.bind(replace(self.g, version=2), START)
        finally:
            w.db.rollback()
        self.assertEqual(w.flush(), 1)


if __name__ == "__main__":
    unittest.main()
