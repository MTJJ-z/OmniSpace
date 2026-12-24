"""Freeze HA observations with the live read-only credential, replay from SQLite."""

from __future__ import annotations

import json
import time
from contextlib import closing
from hashlib import sha256

from omni.journal import Collector, Grant
from omni.replay import Replay
from omni.world import BATH

from .entity_feed import StateFeed
from .virtual_signals import CHANNELS, HOME


def grant(name, training=False):
    start = int(time.time())
    return Grant(
        name,
        HOME,
        "unknown",
        (BATH,),
        tuple((k, "state") for k in CHANNELS),
        ("replay", "state") if training else ("replay",),
        start,
        start + 1800,
        origin="isolated_ha",
    )


def binding_record(b):
    # The pseudonym preserves identity through a move but excludes the
    # disposable MQTT topic suffix and HA user or device configuration.
    return dict(
        entity=b.entity,
        feature=b.feature,
        room=b.target,
        node=sha256(b.node.encode()).hexdigest(),
        registry=sha256(json.dumps(b.registry).encode()).hexdigest(),
        platform=b.platform,
        unit=b.unit,
        ttl=b.ttl,
    )


def reading(fact):
    return dict(value=fact.value, validity=fact.validity, events=[e["event_id"] for e in fact.evidence])


def at_cut(snap):
    return {kind: reading(snap.fact(BATH, kind)) for kind in CHANNELS.values()}


class Journal:
    def __init__(self, writer, login, rig):
        self.writer = writer
        self.login = login
        self.rig = rig
        self.feed = self.client = None
        self.events = []
        self.epochs = []
        self.cuts = []

    def stop(self):
        if self.client:
            last = self.client.seq
            self.client.close()
            self.client = None
            feed = self.feed
            if feed is None:
                return time.time()
            assert last == 1 + self.epochs[-1]["pings"] == feed.subscription + self.epochs[-1]["pings"]
            self.epochs[-1].update(
                end=time.time(),
                outdated=feed.outdated,
                extra=feed.filtered,
                duplicate_checks=feed.discarded,
                repeated=feed.repeated,
            )
            assert feed.filtered == 0
            self.feed = None
        return time.time()

    def start(self, graph, prime=None):
        assert self.client is None
        w = self.writer
        mark = time.time()
        w.bind(graph, mark)
        if prime:
            prime()
        self.client = self.login()
        self.feed = StateFeed(self.client, w, self.rig.sampled)
        projection = self.feed.graph
        assert all(not b.actions and not b.verifies for b in projection.bindings)
        self.epochs.append(
            dict(
                version=projection.version,
                since=mark,
                bound=[binding_record(b) for b in projection.bindings],
                requested=sorted(self.feed.reader.addresses),
                pings=0,
            )
        )
        return self.receive()

    def receive(self):
        first = len(self.feed.readout)
        update = self.feed.read()
        for r in self.feed.readout[first:]:
            assert r["observed"] is not None
            self.events.append(dict(version=self.feed.version, **r))
        return update

    def fence(self):
        # A WebSocket ping is ordered on this reader's own socket. If even one
        # unapproved state event is queued, we would see it before the pong.
        peer = self.client
        peer.seq += 1
        self.epochs[-1]["pings"] += 1
        peer.ws.send(json.dumps(dict(type="ping", id=peer.seq)))
        raw = json.loads(peer.ws.recv())
        assert raw.get("type") == "pong" and raw.get("id") == peer.seq, "unexpected subscribed change"

    def cut(self, group, action, *, proof=None):
        writer = self.writer
        cid = "cut" + str(len(self.cuts))
        instant, mark = writer.checkpoint(group, cid, action)
        with Replay(writer.path, writer.scope, "replay", time.time) as view:
            snap = view.live(instant)
            facts = at_cut(snap)
            decision = view.decision(cid, time.time())
            assert decision["branch"] == "not_run" and not decision["ran"]
            assert len(snap.samples) == sum(r["version"] == snap.graph.version for r in self.events)
        audit = self.rig.audit()
        row = dict(
            group=group,
            action=action,
            id=cid,
            at=instant,
            mark=mark,
            version=snap.graph.version,
            count=len(self.events),
            facts=facts,
            branch=decision["branch"],
            gaps=list(snap.gaps),
            audit=audit,
            proof=proof,
        )
        self.cuts.append(row)
        return row

    def finalize(self):
        self.stop()
        w = self.writer
        end = time.time()
        with Replay(w.path, w.scope, "replay", time.time) as view:
            for row in self.cuts:
                saved = view.decision(row["id"], end)
                assert saved["mark"] == row["mark"] and saved["version"] == row["version"]
                assert saved["branch"] == "not_run" and not saved["attempt"]
                for kind, r in row["facts"].items():
                    d = saved["facts"].get(BATH + "/" + kind)
                    if d is None:
                        assert r["validity"] == "missing"
                    else:
                        assert (d["value"], d["validity"]) == (r["value"], r["validity"])
                        assert [ev["event_id"] for ev in d["evidence"]] == r["events"]
                assert at_cut(view.live(row["at"])) == row["facts"]
            evidence = view.evidence(end)
            assert len(evidence) == len(self.events)
            assert all(r["actor"] == "unknown" for r in evidence)
        try:
            with Replay(w.path, w.scope, "state", time.time):
                raise AssertionError("本轮未授权训练")
        except PermissionError:
            pass
        return dict(epochs=self.epochs, cuts=self.cuts, events=self.events, training_denied=True)


def deletion(core, rig, login, graph, stimulate):
    """Use a second grant for a separate deletion test. Return counts only."""
    path = core.folder / "withdraw.db"
    with Collector(path, grant("withdraw", True), time.time) as w, closing(login()) as peer:
        w.bind(graph, time.time())
        stimulate()
        feed = StateFeed(peer, w, rig.sampled)
        assert feed.read()
        w.checkpoint("wipe", "decision", "state")
        w.register_derivative("dummy-version", "state", "dataset")
        with (
            Replay(path, w.scope, "state", time.time) as train,
            Replay(path, w.scope, "replay", time.time) as view,
        ):
            count = len(view.evidence(time.time()))
            assert count and train.before("decision", time.time()).samples
            w.revoke("state")
            try:
                train.before("decision", time.time())
                raise AssertionError("训练权限仍在")
            except PermissionError:
                pass
            assert len(view.evidence(time.time())) == count
            w.revoke()
            for read in (lambda: view.live(time.time()), feed.read):
                try:
                    read()
                    raise AssertionError("撤权后仍可访问")
                except PermissionError:
                    pass
            assert not feed.readout and not w.messages
            assert w.db.execute("SELECT count(*) FROM events").fetchone()[0] == 0
            assert (
                w.db.execute("SELECT review FROM uses WHERE asset='dummy-version'").fetchone()[0] == 1
            )
            return dict(initial=count, training_denied=True, remaining=0, recheck=1, reader_closed=True)
