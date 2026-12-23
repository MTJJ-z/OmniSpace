import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from omni.h07 import CASES, HEATER, REPLY, START, TV, build, consent, living_graph, sample
from omni.ingress import Ingress
from omni.journal import Collector, last_seq
from omni.replay import Replay
from omni.world import MASTER

HEAT = "switch.bath_heat"
MEDIA = "media_player.tv"


class Harness(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.db = self.dir / "lab.db"
        self.now = START
        self.g = living_graph()
        self.grant = consent(self.g, extra=(("switch.new_name", "state"),))

    def collect(self, scope=None, **options):
        w = Collector(self.db, scope or self.grant, lambda: self.now, **options)
        self.addCleanup(w.close)
        return w

    def read(self, use="replay", id="h07"):
        r = Replay(self.db, id, use, lambda: self.now)
        self.addCleanup(r.close)
        return r


class CaptureTests(Harness):
    def test_whitelist_privacy_and_authority(self):
        grant = replace(self.grant, channels=((MEDIA, "state"),), purposes=("replay",))
        w = self.collect(grant)
        w.bind(self.g, START - 60)
        with self.assertRaises(PermissionError):
            w.ingest(sample(self.g, HEAT, True, START))
        with self.assertRaises(PermissionError):
            w.ingest(replace(sample(self.g, MEDIA, True, START), home="other"))
        with self.assertRaises(PermissionError):
            w.ingest(replace(sample(self.g, MEDIA, True, START), registry=("x",)))
        with self.assertRaises(PermissionError):
            self.read("state")
        with self.assertRaises(ValueError):
            replace(grant, rooms=(MASTER,))
        with self.assertRaises(ValueError):
            replace(grant, origin="production")
        with self.assertRaises(ValueError):
            replace(grant, channels=((MEDIA, "media_title"),))
        self.assertTrue(w.ingest(sample(self.g, MEDIA, "sensitive_media_title", START)))
        r = self.read()
        self.assertEqual(r.live(START).fact(TV, "playing").validity, "invalid")
        self.assertFalse(any(b.actions for b in r.live(START).graph.bindings))
        self.assertNotIn(b"sensitive_media_title", self.db.read_bytes())
        with self.assertRaises(sqlite3.OperationalError):
            r.db.execute("DELETE FROM events")
        with self.assertRaises(PermissionError):
            r.sample("D", START)

    def test_isolation_even_when_ids_match(self):
        w = self.collect()
        w.bind(self.g, START)
        second = living_graph("H-08")
        w2 = self.collect(consent(second, id="other"))
        w2.bind(second, START)
        w.ingest(sample(self.g, HEAT, True, START))
        w2.ingest(sample(second, HEAT, False, START))
        self.assertTrue(self.read().live(START).fact(HEATER, "heating").value)
        self.assertFalse(self.read(id="other").live(START).fact(HEATER, "heating").value)
        w.register_derivative("version1", "state", "model")
        with self.assertRaises(PermissionError):
            w2.register_derivative("version1", "state", "model")
        w.revoke()
        self.assertTrue(self.read(id="other").evidence(START))
        with self.assertRaises(PermissionError):
            self.collect()

    def test_freeze_excludes_backfills_and_future_values(self):
        w = self.collect()
        w.bind(self.g, START - 200)
        first = sample(self.g, HEAT, True, START - 40)
        self.assertTrue(w.ingest(first))
        self.assertTrue(w.ingest(sample(self.g, HEAT, False, START - 10, visibility=45)))
        self.assertTrue(w.ingest(replace(sample(self.g, HEAT, False, START - 5), available_at=None)))
        cut = w.freeze("E", "D", START, "play", {"quiet": "eligible"}, "quiet", 1)
        self.now = START + 80
        # Imported data claiming to have been visible earlier is not in the old cursor.
        self.assertTrue(w.ingest(sample(self.g, HEAT, False, START - 1)))
        reader = self.read()
        self.assertFalse(reader.live(START).fact(HEATER, "heating").value)
        decision = reader.decision("D", self.now)
        fact = decision["facts"][HEATER + "/heating"]
        self.assertEqual(decision["mark"], cut)
        self.assertTrue(fact["value"])
        self.assertEqual(len(fact["evidence"]), 1)
        self.assertEqual(fact["evidence"][0]["event_id"], first.event_id)
        with self.assertRaises(ValueError):
            reader.live(self.now + 1)
        with self.assertRaises(ValueError):
            reader.decision("D", START - 1)
        with self.assertRaises(ValueError):
            w.ingest(replace(first, available_at=START - 90))

    def test_dedup_reorder_and_queue_gap(self):
        w = self.collect(capacity=2)
        w.bind(self.g, START - 100)
        newest = sample(self.g, HEAT, True, START - 4, event="x")
        older = sample(self.g, HEAT, False, START - 8, late=7, event="y")
        self.assertTrue(w.offer(newest))
        self.assertTrue(w.offer(older))
        self.assertFalse(w.offer(sample(self.g, HEAT, False, START, event="z")))
        self.assertEqual(w.flush(), 2)
        self.assertFalse(w.ingest(newest))
        r = self.read()
        self.assertEqual(len(r.evidence(START)), 2)
        self.assertTrue(r.live(START - 3).fact(HEATER, "heating").value)
        self.assertTrue(r.live(START - 1).fact(HEATER, "heating").value)
        self.assertEqual(r.live(START).fact(HEATER, "heating").validity, "gap")
        self.assertEqual(r.live(START).gaps[0]["reason"], "backlog")
        self.assertFalse(w.ingest(replace(newest, value=False)))
        self.assertEqual(r.live(START).gaps[-1]["reason"], "event_collision")
        self.now += 1
        w.ingest(sample(self.g, HEAT, False, self.now))
        self.assertFalse(r.live(self.now).fact(HEATER, "heating").value)
        self.assertEqual(r.evidence(self.now)[-1]["previous"], {"event_id": "x", "value": True})
        self.now += 1
        row = replace(sample(self.g, HEAT, True, self.now), event_id="")
        w.ingest(row)
        w.ingest(row)
        a, b = r.evidence(self.now)[-2:]
        self.assertTrue(a["suspect_duplicate"] and b["suspect_duplicate"])
        self.assertEqual(a["fingerprint"], b["fingerprint"])

    def test_rename_and_replacement_preserve_past(self):
        w = self.collect()
        w.bind(self.g, START - 1)
        w.ingest(sample(self.g, HEAT, True, START))
        w.freeze("E", "D1", START, "play")
        self.now += 50
        bindings = tuple(
            replace(b, entity="switch.new_name") if b.entity == HEAT else b for b in self.g.bindings
        )
        g2 = replace(self.g, version=2, bindings=bindings)
        w.bind(g2, self.now, visible=self.now + 5)
        r = self.read()
        self.assertEqual(r.live(self.now).graph.version, 1)
        w.ingest(sample(g2, "switch.new_name", False, self.now))
        self.now += 6
        self.assertEqual(r.live(self.now).graph.version, 2)
        self.assertFalse(r.live(self.now).fact(HEATER, "heating").value)
        self.assertTrue(r.decision("D1", self.now)["facts"][HEATER + "/heating"]["value"])
        self.assertTrue(r.evidence(START)[0]["sample"]["entity"] == HEAT)
        w.ingest(sample(self.g, HEAT, False, START + 2, late=54))
        with self.assertRaises(PermissionError):
            w.ingest(sample(self.g, HEAT, True, self.now))
        changed = tuple(
            replace(b, uid="new-registry") if b.feature == "heating" else b for b in bindings
        )
        with self.assertRaises(ValueError):
            w.bind(replace(g2, version=3, bindings=changed), self.now)

        # A physically new device has both a different registry and Object identity.
        def key(k):
            return "ha/new-heater" if k == HEATER else k

        g3 = replace(
            g2,
            version=3,
            nodes=tuple(replace(n, id=key(n.id)) for n in g2.nodes),
            edges=tuple(replace(e, source=key(e.source), target=key(e.target)) for e in g2.edges),
            bindings=tuple(
                replace(b, node=key(b.node), uid="channel-new-" + str(i)) if b.node == HEATER else b
                for i, b in enumerate(changed)
            ),
        )
        w.bind(g3, self.now)
        self.assertIsNone(r.live(self.now).fact("ha/new-heater", "heating").value)
        self.assertEqual(
            self.read("state").sample("D1", self.now, obj=HEATER, feature="heating", horizon=56)[
                "label"
            ]["reason"],
            "rebound",
        )

    def test_retention_and_selective_revocation(self):
        w = self.collect()
        w.bind(self.g, START)
        w.ingest(sample(self.g, HEAT, True, START))
        w.register_derivative("set", "state", "dataset")
        w.register_derivative("v1", "policy", "model")
        r = self.read("state")
        p = self.read("policy")
        w.revoke("state")
        self.assertEqual(p.review()[0]["review"], 0)
        with self.assertRaises(PermissionError):
            r.review()
        self.assertEqual(w.db.execute("SELECT review FROM uses WHERE asset='set'").fetchone()[0], 1)
        self.assertEqual(len(self.read().evidence(START)), 1)
        self.now = self.grant.expires
        self.assertTrue(w.expire())
        with self.assertRaises(PermissionError):
            p.review()
        self.assertEqual(last_seq(w.db, "h07"), 0)
        self.assertEqual(w.db.execute("SELECT sum(review) FROM uses").fetchone()[0], 2)
        self.assertNotIn(b"switch.bath_heat", self.db.read_bytes())

    def test_isolated_filter_never_stores_attributes(self):
        grant = replace(self.grant, origin="isolated_ha")
        w = self.collect(grant)
        w.bind(self.g, START - 100)
        wire = Ingress(w)
        raw = {
            "entity_id": MEDIA,
            "state": "playing",
            "attributes": {"media_title": "SECRET_TITLE", "camera": "SECRET_RAW"},
        }
        packet = dict(
            version=1,
            registry=self.g.lookup(MEDIA).registry,
            event_id="tv-1",
            occurred_at=START - 2,
            received_at=START,
            available_at=START,
        )
        self.assertFalse(wire.push(raw | {"entity_id": "not.allowed"}, **packet))
        self.assertFalse(wire.push(raw, **(packet | {"registry": ("media_player", "unknown", "new")})))
        self.assertTrue(wire.push(raw, **packet))
        with self.assertRaises(ValueError):
            wire.drain()
        self.assertEqual(wire.baseline([(raw, packet)]), 1)
        self.assertNotIn(b"SECRET", self.db.read_bytes())
        self.assertEqual(self.read().live(START).fact(TV, "playing").validity, "unsampled")
        self.assertTrue(self.read().evidence(START)[0]["sample"]["baseline"])
        self.assertFalse(hasattr(wire, "call_service"))


class DecisionTests(Harness):
    def test_intervention_feedback_masks(self):
        for case in CASES:
            with self.subTest(case):
                self.db = self.dir / (case + ".sqlite")
                scope = build(self.db, case)
                self.now = START + REPLY + 60
                r = self.read()
                early = r.episodes(START)
                self.assertEqual(len(early), 1)
                self.assertIsNone(early[0]["reward"])
                self.assertEqual(early[0]["branch"], "not_run" if case == "not_run" else "wait")
                at12 = r.episodes(START + 720)
                self.assertEqual(len(at12), 2)
                self.assertIsNone(at12[1]["reward"])
                self.assertIsNone(at12[1]["goal"])
                self.assertEqual(r.evidence(START + 720)[-1]["actor"], "unknown")
                final = r.episodes(self.now)
                self.assertIsNone(final[0]["reward"])
                self.assertEqual(final[1]["reward"], {"helpful": 1, "bothered": -1}.get(case))
                self.assertEqual(
                    final[1]["branch"],
                    {
                        "helpful": "answered",
                        "bothered": "answered",
                        "read": "unanswered",
                        "gap": "unanswered",
                        "revoked": "withdrawn",
                    }.get(case, case),
                )
                state = self.read("state")
                before = state.sample("D2", START + 599, obj=HEATER, feature="heating", horizon=300)
                self.assertEqual(before["label"]["reason"], "incomplete")
                at5 = state.sample("D2", self.now, obj=HEATER, feature="heating", horizon=300)
                at7 = state.sample("D2", self.now, obj=HEATER, feature="heating", horizon=420)
                if case == "gap":
                    self.assertEqual(at5["label"]["reason"], "gap")
                    self.assertEqual(at7["label"]["reason"], "gap")
                else:
                    self.assertIs(at5["label"]["value"], True)
                    self.assertIs(at7["label"]["value"], False)
                censored = state.sample("D1", self.now, obj=HEATER, feature="heating", horizon=720)
                if case not in ("not_sent", "failed", "quiet", "not_run"):
                    self.assertEqual(censored["label"]["reason"], "intervention")
                    self.assertEqual(censored["stop"], START + 300)
                else:
                    self.assertIs(censored["label"]["value"], False)
                policy = self.read("policy").sample("D2", self.now)
                goal = self.read("goal").sample("D2", self.now)
                self.assertEqual(goal["goal"], {"helpful": "off", "bothered": "keep"}.get(case))
                self.assertEqual(policy["reward"], final[1]["reward"])
                self.assertNotIn("goal", policy)
                self.assertNotIn("reward", goal)
                self.assertNotIn("reward", at5)
                self.assertNotIn("rating", json.dumps(at7))
                self.assertEqual(scope.origin, at5["origin"])
                if case == "revoked":
                    self.assertEqual(r.decision("D2", START + REPLY)["reward"], 1)

    def test_typical_cannot_read_target_lineage_or_power(self):
        build(self.db)
        self.now = START + REPLY
        reader = self.read("state")
        sample_data = reader.sample("D2", self.now, obj=HEATER, feature="heating", typical=True)
        self.assertTrue(sample_data["label"]["value"])
        self.assertIsNone(sample_data["chosen"])
        for item in sample_data["inputs"]:
            self.assertNotIn(
                item["entity"],
                [HEAT, "binary_sensor.bath_panel", "sensor.bath_power", "sensor.independent"],
            )
            self.assertLessEqual(item["available_at"], START + 300)
        self.assertIn(MEDIA, {x["entity"] for x in sample_data["inputs"]})
        with self.assertRaises(PermissionError):
            reader.evidence(START)
        with self.assertRaises(PermissionError):
            reader.sample("D2", self.now, obj=MASTER, feature="temperature", horizon=10)

    def test_no_chaining_without_matching_delivery(self):
        w = self.collect()
        w.bind(self.g, START)
        w.freeze("E", "D", START, "play", {"remind": "eligible"}, "remind", None)
        w.interaction("D", "A", START, "failed")
        with self.assertRaises(ValueError):
            w.interaction("D", "A2", START, "read")
        with self.assertRaises(ValueError):
            w.feedback("R", "A", START, "U", rating="helpful")
        with self.assertRaises(PermissionError):
            w.feedback("R", "A", START, "V", rating="helpful")
        with self.assertRaises(ValueError):
            w.freeze("E", "D2", START, "play", {"execute": "eligible"}, "execute", 1)
        w.freeze("E2", "X", START, "play", {"ask": "eligible"}, "ask", 0.5)
        w.interaction("X", "Y", START, "delivered")
        with self.assertRaises(ValueError):
            w.feedback("R", "Y", START, "U")
        w.feedback("R", "Y", START, "U", goal="keep")
        with self.assertRaises(ValueError):
            w.feedback("R2", "Y", START, "U", goal="off")
        w.register_derivative("trial", "policy", "model")
        w.feedback("R2", "Y", START, "U", goal="off", replaces="R")
        self.assertEqual(self.read("policy").review()[0]["review"], 1)
        self.assertIsNone(self.read("policy").sample("D", self.now)["probability"])
