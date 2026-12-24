"""Narrow subscription for a disposable read-only HA client. No service interface."""

from __future__ import annotations

import json
from dataclasses import replace
from math import isfinite

from omni.ha_stream import EntityStream, NeedResync
from omni.ingress import Ingress
from omni.journal import Collector, grant_for, last_seq, topology
from omni.native import compatible
from omni.replay import Replay


def display_value(sample, source):
    # Audit logs are another export. Never echo an unsupported HA string.
    if sample["quality"] == "missing":
        return "unavailable" if source == "unavailable" else "unknown"
    if sample["quality"] != "valid":
        return sample["quality"]
    v = sample["value"]
    if type(v) is bool:
        return "on" if v else "off"
    return str(v)


class StateFeed:
    """One registration epoch. Only approved scalars reach the experiment report."""

    def __init__(self, client, writer: Collector, sampled):
        self.writer = writer
        self.clock = writer.clock
        self.started = self.clock()
        self.sampled = sampled
        grant = grant_for(writer.db, writer.scope, self.started, "replay")
        self.version = max(writer.graphs)
        self.since, self.graph = writer.graphs[self.version]
        channels = tuple(b.address for b in self.graph.bindings)
        self.reader = EntityStream(replace(grant, channels=channels))
        self.port = Ingress(writer)
        self.readout = []
        self.discarded = 0
        self.repeated = 0
        self.outdated = 0
        self.filtered = 0
        self._check()
        client.call("subscribe_entities", entity_ids=sorted(self.reader.addresses))
        self.subscription = client.seq
        self.receive = client.ws.recv

    def _check(self):
        w = self.writer
        grant_for(w.db, w.scope, self.clock(), "replay")
        graph = topology(w.db, w.scope, self.clock(), last_seq(w.db, w.scope))
        if graph != self.graph or max(w.graphs, default=0) != self.version:
            raise NeedResync("上一版本已失效")

    def read(self):
        if self.reader.stopped:
            raise NeedResync("请重新核对绑定并建立订阅")
        reason = "identity"
        try:
            while True:
                self._check()
                reason = "disconnect"
                msg = json.loads(self.receive())
                arrived = self.clock()
                self._check()
                if msg.get("type") != "event" or msg.get("id") != self.subscription:
                    raise NeedResync("订阅消息不匹配")
                reason = "identity"
                data = msg["event"]
                baseline = not self.reader.ready
                changes = self.reader.read(data)
                for item in changes:
                    binding = self.graph.lookup(item.entity)
                    if not binding or not compatible(binding, item.metadata):
                        raise NeedResync("实体含义与已授权的通道不符")
                for key in ("a", "c", "r"):
                    self.filtered += len(set(data.get(key, ())) - self.reader.addresses)
                reason = "invalid_clock"
                records = self._prepare(changes, baseline, arrived)
                reason = "resync"
                rows = self._deliver(records, baseline)
                self.started = arrived
                if rows or baseline:
                    return rows
        except PermissionError:
            self.reader.stopped = True
            self.reader.meta.clear()
            self.readout.clear()
            raise
        except Exception:
            self.reader.stopped = True
            self.reader.meta.clear()
            self.writer.gap(reason, self.started, self.clock())
            raise

    def _prepare(self, changes, baseline, arrived):
        records = []
        for item in changes:
            # A new subscription can inherit an old HA state. It cannot
            # certify a measurement in this registration epoch.
            if item.changed < self.since and baseline:
                self.outdated += 1
                continue
            measured = self.sampled(item)
            if measured is not None and not (
                type(measured) in (int, float)
                and isfinite(measured)
                and self.since <= measured <= item.changed
            ):
                raise NeedResync("仪表采样时间不属于本次绑定")
            if not self.since <= item.changed <= arrived:
                raise NeedResync("HA 状态时间超出接收区间")
            event = dict(
                registry=self.graph.lookup(item.entity).registry,
                version=self.version,
                event_id=item.event_id,
                observed_at=measured,
                occurred_at=item.changed,
                received_at=arrived,
            )
            records.append((item.payload(), event))
        return records

    def _deliver(self, records, baseline):
        w = self.writer
        mark = last_seq(w.db, w.scope)
        # Handoff to the local consumer and completion of its durable write
        # are different cuts. Pin every decision on the committed prefix.
        accepted = self.clock()
        for _, evidence in records:
            evidence["available_at"] = accepted
        if baseline:
            added = self.port.baseline(records)
        else:
            for row, evidence in records:
                self.port.push(row, **evidence)
            added = self.port.drain()
        committed = self.clock()
        with Replay(w.path, w.scope, "replay", self.clock) as replay:
            fresh = {
                r["sample"]["event_id"]: r["sample"]
                for r in replay.evidence(committed)
                if r["seq"] > mark and r["version"] == self.version
            }
        if (
            len(fresh) != added
            or w.db.execute(
                "SELECT 1 FROM events WHERE scope=? AND seq>? AND kind='gap'", (w.scope, mark)
            ).fetchone()
        ):
            raise NeedResync("本批观测存在缺口")
        self.repeated += len(records) - added
        published = {}
        for row, event in records:
            s = fresh.get(event["event_id"])
            if s is None:
                continue
            state = display_value(s, row["state"])
            self.readout.append(
                dict(
                    entity=s["entity"],
                    state=state,
                    quality=s["quality"],
                    unit=s["unit"],
                    observed=s["observed_at"],
                    occurred=s["occurred_at"],
                    received=s["received_at"],
                    accepted=s["available_at"],
                    available=committed,
                    event=s["event_id"],
                    baseline=s["baseline"],
                )
            )
            published[s["entity"]] = state
            self.port.push(row, **event)
        if self.port.drain():
            raise AssertionError("重传事件不应再次计数")
        self.discarded += len(published)
        return published
