"""The same local consent may be in use by multiple connections during withdrawal."""

import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier

from omni.h07 import START, consent, living_graph, sample
from omni.ingress import Ingress
from omni.journal import Collector, grant_for, last_seq
from omni.replay import Replay


class TestRevocation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "trial.db"
        self.graph = living_graph()
        self.grant = consent(self.graph)
        self.sample = sample(self.graph, "switch.bath_heat", True, START)
        self.now = START

    def clock(self):
        return self.now

    def collect(self, grant=None, path=None):
        obj = Collector(path or self.path, grant or self.grant, self.clock, capacity=1)
        self.addCleanup(obj.close)
        return obj

    def test_stale_writer_cannot_reinstate_removed_purpose(self):
        a = self.collect()
        a.bind(self.graph, START - 1)
        b = self.collect()
        b.register_derivative("v1", "state", "model")
        with Replay(self.path, self.grant.id, "state", self.clock) as reader:
            self.assertEqual(reader.review()[0]["review"], 0)
            a.revoke("state")
            b.revoke("goal")
            with self.assertRaises(PermissionError):
                reader.review()
            with self.assertRaises(PermissionError):
                b.register_derivative("v2", "state", "dataset")
            self.assertEqual(grant_for(a.db, a.scope, START).purposes, ("replay", "policy"))
            self.assertEqual(a.policy, b.policy)
            self.assertEqual(a.db.execute("SELECT review FROM uses").fetchone()[0], 1)
            self.assertTrue(b.ingest(self.sample))
            with Replay(self.path, a.scope, "replay", self.clock) as remaining:
                self.assertEqual(len(remaining.evidence(START)), 1)
            with self.assertRaises(ValueError):
                a.revoke("")
            self.assertEqual(grant_for(a.db, a.scope, START), b.policy)

    def test_active_queues_and_independent_homes(self):
        a = self.collect()
        a.bind(self.graph, START - 10)
        b = self.collect()
        second_graph = living_graph(home="second")
        other = self.collect(consent(second_graph, id="other"))
        other.bind(second_graph, START - 10)
        other.offer(sample(second_graph, "switch.bath_heat", True, START))
        elsewhere = self.collect(path=self.path.with_name("isolated.db"))
        elsewhere.bind(self.graph, START - 10)
        elsewhere.offer(self.sample)
        a.offer(self.sample)
        b.offer(self.sample)
        self.assertFalse(b.offer(self.sample))
        self.assertTrue(b.dropped)
        a.revoke("policy")
        self.assertFalse(a.messages or b.messages or b.dropped)
        self.assertTrue(b.offer(self.sample))
        a.revoke()
        self.assertFalse(b.messages or b.dropped or b.graphs)
        for operation in (
            lambda: b.offer(self.sample),
            b.flush,
            lambda: b.ingest(self.sample),
            lambda: b.bind(self.graph, START),
        ):
            with self.assertRaises(PermissionError):
                operation()
        b.revoke("state")
        b.revoke()
        self.assertEqual(last_seq(a.db, a.scope), 0)
        self.assertEqual(other.flush(), 1)
        self.assertEqual(elsewhere.flush(), 1)
        with self.assertRaises(PermissionError):
            self.collect()

    def test_other_process_checks_before_commit(self):
        a = self.collect()
        a.bind(self.graph, START - 10)
        self.assertTrue(a.offer(self.sample))
        subprocess.run(
            [
                sys.executable,
                "-c",
                """
import sys
from omni.h07 import START, consent, living_graph
from omni.journal import Collector
with Collector(sys.argv[1],consent(living_graph()),lambda: START) as writer:
    writer.revoke()
""",
                str(self.path),
            ],
            check=True,
            cwd=Path(__file__).resolve().parents[1],
            timeout=15,
        )
        with self.assertRaises(PermissionError):
            a.flush()
        self.assertFalse(a.messages or a.graphs)
        self.assertEqual(last_seq(a.db, a.scope), 0)

    def test_overlapping_writes(self):
        a = self.collect()
        a.bind(self.graph, START - 10)

        def race(ops):
            gate = Barrier(len(ops), timeout=8)

            def use(job):
                with Collector(self.path, self.grant, self.clock) as w:
                    gate.wait()
                    return job(w)

            with ThreadPoolExecutor(max_workers=len(ops)) as pool:
                return list(pool.map(use, ops))

        self.assertEqual(sorted(race([lambda w: w.ingest(self.sample)] * 4)), [False] * 3 + [True])
        race([lambda w: w.revoke("state"), lambda w: w.revoke("goal")])
        self.assertEqual(grant_for(a.db, a.scope, START).purposes, ("replay", "policy"))
        self.assertEqual(last_seq(a.db, a.scope), 2)

    def test_offered_on_other_thread_and_revoked_ingress(self):
        grant = replace(self.grant, origin="isolated_ha")
        a = self.collect(grant)
        a.bind(self.graph, START)
        b = self.collect(grant)
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.assertTrue(pool.submit(b.offer, self.sample).result())
        self.assertEqual(b.flush(), 1)
        wire = Ingress(b)
        a.revoke()
        with self.assertRaises(PermissionError):
            wire.push(
                {"entity_id": self.sample.entity},
                registry=self.sample.registry,
                version=self.graph.version,
                event_id="abandoned",
                occurred_at=START,
                received_at=START,
                available_at=START,
            )
