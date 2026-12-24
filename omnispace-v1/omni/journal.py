"""Single-writer journal for isolated sources. There is no HA service client."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import deque
from dataclasses import asdict, dataclass, replace
from functools import wraps
from hashlib import sha256
from pathlib import Path
from threading import Lock
from weakref import WeakSet
from zoneinfo import ZoneInfo

from .world import BATH, LIVING, Graph, Sample, normalize

PURPOSES = {"replay", "state", "goal", "policy"}
OBSERVABLE = {
    "occupied",
    "temperature",
    "humidity",
    "water",
    "heating",
    "playing",
    "light",
    "vent",
    "drying",
    "power",
    "mist",
    "mode",
}
AGENTS = {"unknown", "member", "automation", "timer", "device", "agent"}
QUALITY = {"valid", "missing", "assumed", "unverified", "invalid", "unsampled", "conflict"}
DELIVERY = {"not_sent", "failed", "delivered", "read"}
DECISIONS = {"wait", "quiet", "suggest", "ask", "remind"}
RATINGS = {"helpful": 1, "bothered": -1, "unknown": None, "withdrawn": None}
GOALS = {"off", "keep", "unknown"}
REASONS = {
    "eligible",
    "unavailable",
    "uncertain",
    "trial",
    "cooldown",
    "denied",
    "occupied",
    "off",
    "budget",
    "stopped",
    "late",
    "gap",
}
GAPS = {"disconnect", "restart", "backlog", "invalid_clock", "identity", "event_collision", "resync"}
ORIGINS = {"simulation", "isolated_ha"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS grants(
  id TEXT PRIMARY KEY, home TEXT NOT NULL, person TEXT NOT NULL, policy TEXT, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL REFERENCES grants(id), kind TEXT NOT NULL,
  eid TEXT NOT NULL, occurred INTEGER NOT NULL, received INTEGER NOT NULL, available INTEGER,
  version INTEGER NOT NULL, data TEXT NOT NULL, UNIQUE(scope,kind,eid)
);
CREATE INDEX IF NOT EXISTS reading ON events(scope,kind,version,available,occurred);
CREATE TABLE IF NOT EXISTS uses(
  asset TEXT NOT NULL, scope TEXT NOT NULL REFERENCES grants(id), purpose TEXT NOT NULL,
  kind TEXT NOT NULL, review INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(asset,scope,purpose)
);
"""


def uid(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_./:@+-]{1,128}", value):
        raise ValueError("标识符须为本地代号")
    return value


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def timestamps(*times):
    # SQLite keeps nonintegral seconds as REAL even in the legacy INTEGER-affinity
    # columns. Never round a late arrival down to an earlier decision time.
    if not all(type(n) in (int, float) and 0 <= n < 2**50 for n in times):
        raise ValueError("事件时间须为有限的 UTC 秒数")


def seconds(*times):
    if not all(type(n) is int and 0 <= n < 2**50 for n in times):
        raise ValueError("时间须为 UTC 整秒")


@dataclass(frozen=True)
class Grant:
    """One immutable consent epoch. Re-enrolment requires a new ID."""

    id: str
    home: str
    person: str
    rooms: tuple[str, ...]
    channels: tuple[tuple[str, str], ...]
    purposes: tuple[str, ...]
    start: int
    expires: int
    origin: str = "simulation"
    zone: str = "Asia/Shanghai"

    def __post_init__(self):
        for v in (self.id, self.home, self.person):
            uid(v)
        for a, b in self.channels:
            uid(a)
            uid(b)
            if b not in ("state", "temperature", "current_temperature", "current_humidity", "power"):
                raise ValueError("属性不在白名单")
        seconds(self.start, self.expires)
        ZoneInfo(self.zone)
        if (
            not self.rooms
            or set(self.rooms) - {LIVING, BATH}
            or not self.channels
            or self.origin not in ORIGINS
            or not self.purposes
            or set(self.purposes) - PURPOSES
            or self.expires <= self.start
        ):
            raise ValueError("采集范围无效")


def restrict(graph: Graph, scope: Grant):
    if graph.home != scope.home:
        raise PermissionError("其他家庭")
    keep = set(scope.rooms)
    for room in scope.rooms:
        parent = graph.node(room).parent
        while parent:
            keep.add(parent)
            parent = graph.node(parent).parent
    channels = []
    for b in graph.bindings:
        if b.address not in scope.channels or b.feature not in OBSERVABLE:
            continue
        source = graph.node(b.node)
        if source.parent not in scope.rooms:
            continue
        if b.target and b.target not in scope.rooms:
            target = graph.node(b.target)
            # A semantic appliance/item is not a room grant. Both the
            # source and the target must be in the same allowed room.
            if target.kind not in ("appliance", "item") or target.parent != source.parent:
                continue
            keep.add(target.id)
        for key in (b.node, b.entity, b.platform, b.lineage):
            uid(key)
        if b.uid:
            uid(b.uid)
        if b.unit not in (None, "°C", "°F", "K", "%", "W", "kW"):
            raise ValueError("单位未登记")
        channels.append(replace(b, actions=(), verifies=()))
        keep.add(b.node)
    if not channels:
        raise ValueError("授权范围内没有可采集通道")
    for n in graph.nodes:
        if n.parent in scope.rooms and n.kind in ("item", "door", "window", "wall"):
            keep.add(n.id)
    # Never persist friendly names or other registry attributes.
    nodes = tuple(replace(n, name=uid(n.id), area=None) for n in graph.nodes if n.id in keep)
    edges = tuple(e for e in graph.edges if e.source in keep and e.target in keep)
    return replace(graph, nodes=nodes, bindings=tuple(channels), edges=edges)


def connect(path, *, read_only=False):
    path = Path(path)
    if not read_only:
        path.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(
        path.resolve().as_uri() + ("?mode=ro" if read_only else "?mode=rwc"), uri=True, timeout=6
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if read_only:
        db.execute("PRAGMA query_only=ON")
    else:
        db.execute("PRAGMA secure_delete=ON")
        db.executescript(SCHEMA)
    return db


def _stored_grant(db, id):
    row = db.execute("SELECT policy FROM grants WHERE id=?", (id,)).fetchone()
    if not row or not row[0]:
        return None
    policy = json.loads(row[0])
    return Grant(
        **(
            policy
            | {
                "channels": tuple(tuple(r) for r in policy["channels"]),
                "rooms": tuple(policy["rooms"]),
                "purposes": tuple(policy["purposes"]),
            }
        )
    )


def grant_for(db, id, now, purpose=None):
    policy = _stored_grant(db, id)
    if policy is None:
        raise PermissionError("授权不存在或已撤回")
    if not policy.start <= now < policy.expires or (purpose and purpose not in policy.purposes):
        raise PermissionError("授权已过期或用途未经许可")
    return policy


def topology(db, scope, at, seq, version=None):
    row = db.execute(
        """SELECT version,data,occurred,seq FROM events WHERE kind='topology' AND scope=?
                       AND occurred<=? AND received<=? AND available<=? AND seq<=?
                       ORDER BY occurred DESC,seq DESC LIMIT 1""",
        (scope, at, at, at, seq),
    ).fetchone()
    if not row or version is not None and row["version"] != version:
        raise ValueError("没有在截点已知且有效的拓扑")
    return Graph.restore(json.loads(row["data"]))


def last_seq(db, scope):
    return db.execute("SELECT coalesce(max(seq),0) FROM events WHERE scope=?", (scope,)).fetchone()[0]


def _previous(db, scope, kind, id):
    return db.execute(
        "SELECT * FROM events WHERE scope=? AND kind=? AND eid=?", (scope, kind, id)
    ).fetchone()


# Local queues only need a short in-memory lock. SQLite is the authority
# across connections and processes, checked again before a batch is consumed.
_live = WeakSet()
_readers = Lock()


def _atomic(method):
    @wraps(method)
    def apply(self, *args, **kwargs):
        if self.db.in_transaction:
            # The same consumer may call ingest or gap inside flush.
            return method(self, *args, **kwargs)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                current = self._check()
            except PermissionError:
                self._discard(None)
                raise
            if current != self.policy:
                self._discard(current)
            self._refresh_topology()
            return method(self, *args, **kwargs)

    return apply


class Collector:
    """Caller supplies a lab clock. Only allowed numeric and enumerated fields enter the queue."""

    def __init__(self, path, grant: Grant, clock, capacity=128):
        if type(capacity) is not int or not 1 <= capacity <= 4096:
            raise ValueError("队列上限无效")
        self.clock = clock
        self.policy = grant
        self.scope = grant.id
        self.path = Path(path).resolve()
        self.capacity = capacity
        self.messages = deque()
        self.dropped = None
        self._pending_loss = None
        self.guard = Lock()
        self.db = connect(path)
        self.graphs = {}
        try:
            with self.db:
                self.db.execute(
                    "INSERT OR IGNORE INTO grants VALUES(?,?,?,?,?)",
                    (grant.id, grant.home, grant.person, dump(asdict(grant)), grant.expires),
                )
                if grant_for(self.db, self.scope, clock()) != grant:
                    raise PermissionError("授权版本不一致")
                self._refresh_topology()
                with _readers:
                    _live.add(self)
        except Exception:
            self.db.close()
            raise

    def _refresh_topology(self):
        rows = self.db.execute(
            "SELECT version,data,occurred FROM events WHERE scope=? AND kind='topology' AND version>?",
            (self.scope, max(self.graphs, default=0)),
        )
        additional = {r["version"]: (r["occurred"], Graph.restore(json.loads(r["data"]))) for r in rows}
        if additional:
            with self.guard:
                self.graphs.update(additional)

    def _discard(self, policy):
        with self.guard:
            self.messages.clear()
            self.messages = deque()
            self.dropped = self._pending_loss = None
            if policy is None:
                self.graphs.clear()
                self.graphs = {}
            else:
                self.policy = policy

    def close(self):
        with _readers:
            _live.discard(self)
        self._discard(None)
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _check(self, purpose=None):
        return grant_for(self.db, self.scope, self.clock(), purpose)

    def _append(self, kind, eid, at, data, *, version=0, received=None, available=None):
        self._check()
        uid(eid)
        if received is None:
            received = available = at
        timestamps(at, received)
        if available is not None:
            timestamps(available)
            if available < received:
                raise ValueError("可见时间早于接收时间")
        if at < self.policy.start or received < at or received > self.clock():
            raise ValueError("越过采集时间边界")
        cursor = self.db.execute(
            """INSERT INTO events(scope,kind,eid,occurred,received,available,version,data)
             VALUES(?,?,?,?,?,?,?,?)""",
            (self.scope, kind, eid, at, received, available, version, dump(data)),
        )
        return cursor.lastrowid

    def bind(self, graph, effective, received=None, visible=None):
        if self.db.in_transaction:
            raise RuntimeError("发布绑定需要独立事务")
        seq, projection, cache = self._store_binding(graph, effective, received, visible)
        with self.guard:
            if self.graphs is cache:
                cache[graph.version] = effective, projection
        return seq

    @_atomic
    def _store_binding(self, graph, effective, received, visible):
        self._check()
        projection = restrict(graph, self.policy)
        received = effective if received is None else received
        visible = received if visible is None else visible
        if self.graphs:
            latest = max(self.graphs)
            previous, _ = self.graphs[latest]
            if graph.version <= latest or effective <= previous:
                raise ValueError("版本或生效区间倒退")
            # Leaving the observed rooms does not free a physical source ID.
            # Keep all identities if the device has multiple channels of one type.
            known = {}
            for _, old in self.graphs.values():
                for b in old.bindings:
                    if b.trusted:
                        known.setdefault((b.node, b.feature), set()).add(b.registry)
            for b in projection.bindings:
                prior = known.get((b.node, b.feature))
                if b.trusted and prior and b.registry not in prior:
                    raise ValueError("替换设备须建立新来源身份")
        seq = self._append(
            "topology",
            str(graph.version),
            effective,
            projection.as_dict(),
            version=graph.version,
            received=received,
            available=visible,
        )
        return seq, projection, self.graphs

    def _clock_version(self, at):
        return max((v for v, (start, _) in self.graphs.items() if start <= at), default=0)

    def _sanitize(self, s, actor):
        timestamps(s.occurred_at, s.received_at)
        if (
            s.home != self.policy.home
            or type(s.version) is not int
            or s.version not in self.graphs
            or self._clock_version(s.occurred_at) != s.version
        ):
            raise PermissionError("家庭或事件绑定版本不匹配")
        graph = self.graphs[s.version][1]
        b = graph.lookup(s.entity, s.attribute)
        if not b or not isinstance(s.registry, (tuple, list)) or tuple(s.registry) != b.registry:
            raise PermissionError("通道未授权或身份不匹配")
        if s.quality not in QUALITY or type(s.baseline) is not bool or actor not in AGENTS:
            raise ValueError("来源未登记")
        if s.observed_at is not None:
            timestamps(s.observed_at)
            if s.observed_at > s.occurred_at:
                raise ValueError("采样时间错误")
            if s.observed_at < self.graphs[s.version][0]:
                raise PermissionError("当前绑定生效前的观测")
        if s.available_at is not None:
            timestamps(s.available_at)
            if s.available_at < s.received_at:
                raise ValueError("可见时间错误")
        if (
            s.received_at < s.occurred_at
            or s.received_at > self.clock()
            or s.occurred_at < self.policy.start
        ):
            raise ValueError("接收时间错误")
        if s.quality == "invalid":
            clean = replace(s, value=None, unit=b.unit, quality="invalid")
        elif s.value in (None, "unknown", "unavailable"):
            clean = replace(s, value=None, unit=b.unit, quality="missing")
        else:
            try:
                value, unit = normalize(b.feature, s.value, s.unit)
                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError("无效数值")
            except (ValueError, TypeError, OverflowError):
                # Discard unsupported values, including free-form media metadata.
                clean = replace(s, value=None, unit=b.unit, quality="invalid")
            else:
                clean = replace(s, value=value, unit=unit)
        if clean.event_id:
            uid(clean.event_id)
        return replace(clean, registry=b.registry), actor

    def _overflow(self, start, end, count):
        if self.dropped:
            first, last, previous = self.dropped
            start, end, count = min(start, first), max(end, last), count + previous
        self.dropped = start, end, count

    def offer(self, s: Sample, *, actor="unknown"):
        """Non-blocking producer. Only the consumer touches SQLite."""
        with self.guard:
            if self.clock() >= self.policy.expires or not self.graphs:
                raise PermissionError("采集已停止")
            entry = self._sanitize(s, actor)
            if len(self.messages) >= self.capacity:
                self._overflow(s.occurred_at, s.received_at, 1)
                return False
            self.messages.append(entry)
            return True

    def flush(self):
        if self.db.in_transaction:
            raise RuntimeError("提交队列需要独立事务")
        queue, size, written = self._persist_batch()
        # A failed COMMIT leaves the whole prefix available for a later drain.
        # Revocation can replace the queue after COMMIT but before this lock.
        with self.guard:
            if self.messages is queue:
                for _ in range(size):
                    queue.popleft()
                self._pending_loss = None
        return written

    @_atomic
    def _persist_batch(self):
        with self.guard:
            queue = self.messages
            batch = tuple(queue)
            if self._pending_loss:
                self._overflow(*self._pending_loss)
            self._pending_loss = missing = self.dropped
            self.dropped = None
        written = 0
        for s, actor in batch:
            # Another writer may have learned about a rebind since offer().
            # Keep valid pre-change events and record only the stale interval.
            if self._clock_version(s.occurred_at) != s.version:
                self._note_gap("identity", s.occurred_at, s.received_at, 1)
                continue
            written += int(self.ingest(s, actor=actor))
        if missing:
            self.gap("backlog", *missing)
        return queue, len(batch), written

    @_atomic
    def ingest(self, s: Sample, *, actor="unknown"):
        self._check()
        s, actor = self._sanitize(s, actor)
        source = (s.version, s.registry, s.attribute)
        weak = not s.event_id
        fingerprint = sha256(
            dump(
                (source, s.event_id) if not weak else (source, s.observed_at, s.occurred_at, s.value)
            ).encode()
        ).hexdigest()
        if weak:
            s = replace(s, event_id="suspect-" + str(last_seq(self.db, self.scope) + 1))
            eid = s.event_id
        else:
            eid = fingerprint
        previous = _previous(self.db, self.scope, "sample", eid)
        if previous:
            stored = json.loads(previous["data"])["sample"]
            # The same event can arrive once in the startup snapshot and
            # once through the subscription. Keep its original baseline flag.
            if any(
                stored[k] != getattr(s, k)
                for k in (
                    "occurred_at",
                    "value",
                    "entity",
                    "observed_at",
                    "unit",
                    "quality",
                )
            ):
                self._note_gap("event_collision", s.occurred_at, s.received_at, 1)
            return False
        prior = self.db.execute(
            """SELECT data FROM events
           WHERE scope=? AND version=? AND kind='sample' AND occurred<? AND available<=?
           AND json_extract(data,'$.sample.entity')=? AND json_extract(data,'$.sample.attribute')=?
           ORDER BY occurred DESC,seq DESC LIMIT 1""",
            (self.scope, s.version, s.occurred_at, s.received_at, s.entity, s.attribute),
        ).fetchone()
        before = json.loads(prior[0])["sample"] if prior else None
        self._append(
            "sample",
            eid,
            s.occurred_at,
            dict(
                sample=asdict(s),
                actor=actor,
                suspect_duplicate=weak,
                fingerprint=fingerprint,
                previous={"event_id": before["event_id"], "value": before["value"]} if before else None,
            ),
            version=s.version,
            received=s.received_at,
            available=s.available_at,
        )
        return True

    def _note_gap(self, reason, start, end, count):
        timestamps(start, end)
        if reason not in GAPS or start > end or count < 1 or end > self.clock():
            raise ValueError("缺口无效")
        return self._append(
            "gap",
            "G" + str(last_seq(self.db, self.scope) + 1),
            start,
            {"reason": reason, "until": end, "count": count},
            received=self.clock(),
            available=self.clock(),
        )

    @_atomic
    def gap(self, reason, start, end, count=1):
        return self._note_gap(reason, start, end, count)

    @_atomic
    def checkpoint(self, episode, decision, trigger):
        """Pin a passive observation using one live reading under the writer lock."""
        at = self.clock()
        return at, self._record(episode, decision, at, trigger, {}, None, None, None, None)

    @_atomic
    def freeze(
        self,
        episode,
        decision,
        at,
        trigger,
        options=None,
        choice=None,
        probability=None,
        policy="shadow-v1",
        prompt="rules-v1",
    ):
        """Fix the input cursor before a choice. No choice means no policy ran."""
        if at != self.clock():
            raise ValueError("只能在当前决策点定格")
        return self._record(
            episode, decision, at, trigger, options, choice, probability, policy, prompt
        )

    def _record(self, episode, decision, at, trigger, options, choice, probability, policy, prompt):
        self._check()
        for token in (episode, decision, trigger):
            uid(token)
        if choice is not None:
            uid(policy)
            uid(prompt)
        if options is None:
            options = {}
        if not isinstance(options, dict) or set(options) - DECISIONS or set(options.values()) - REASONS:
            raise ValueError("非法候选集")
        if choice is None:
            if options or probability is not None:
                raise ValueError("未运行时没有策略选择")
        elif options.get(choice) != "eligible" or (
            probability is not None
            and (type(probability) not in (int, float) or not 0 < probability <= 1)
        ):
            raise ValueError("选择或概率不合法")
        if choice in ("remind", "ask", "suggest") and self.policy.person == "unknown":
            raise ValueError("不能把家庭行为归给未知成员")
        mark = last_seq(self.db, self.scope)
        graph = topology(self.db, self.scope, at, mark)
        data = dict(
            episode=episode,
            mark=mark,
            trigger=trigger,
            ran=choice is not None,
            options=options,
            choice=choice,
            probability=probability,
            policy=policy if choice else None,
            prompt=prompt if choice else None,
            transform="object-v1",
        )
        self._append("decision", decision, at, data, version=graph.version)
        return mark

    @_atomic
    def interaction(self, decision, action, at, delivery):
        """Record a synthetic interaction attempt. No message is transmitted."""
        if self.policy.origin != "simulation" or delivery not in DELIVERY:
            raise PermissionError("仅支持仿真交互")
        row = _previous(self.db, self.scope, "decision", decision)
        if not row or row["occurred"] > at or self._clock_version(at) != row["version"]:
            raise ValueError("判断不存在、尚未发生或绑定已改变")
        data = json.loads(row["data"])
        if data["choice"] not in ("remind", "ask"):
            raise ValueError("没有对应的交互决策")
        for old in self.db.execute(
            "SELECT data FROM events WHERE scope=? AND kind='attempt'", (self.scope,)
        ):
            if json.loads(old[0])["episode"] == data["episode"]:
                raise ValueError("本次活动已尝试过")
        return self._append(
            "attempt",
            action,
            at,
            dict(decision=decision, episode=data["episode"], delivery=delivery, choice=data["choice"]),
            version=row["version"],
        )

    @_atomic
    def feedback(
        self,
        reply_id,
        action,
        at,
        member,
        *,
        rating="unknown",
        goal="unknown",
        actor="unknown",
        received=None,
        available=None,
        replaces=None,
    ):
        if not set(self._check().purposes) & {"goal", "policy", "replay"}:
            raise PermissionError("未获反馈授权")
        row = _previous(self.db, self.scope, "attempt", action)
        if member != self.policy.person or member == "unknown":
            raise PermissionError("反馈成员不符")
        if (
            not row
            or row["occurred"] > at
            or self._clock_version(at) != row["version"]
            or at - row["occurred"] > 14 * 86400
        ):
            raise ValueError("原交互引用失效")
        data = json.loads(row["data"])
        if data["delivery"] not in ("delivered", "read"):
            raise ValueError("未送达的交互不能记为已评价")
        if rating not in RATINGS or goal not in GOALS or actor not in AGENTS:
            raise ValueError("反馈语义无效")
        if rating == "withdrawn" and (not replaces or goal != "unknown" or actor != "unknown"):
            raise ValueError("撤回不增加标签")
        if rating == "unknown" and goal == "unknown" and actor == "unknown":
            raise ValueError("沉默没有反馈")
        prior = next(
            (
                e
                for e in self.db.execute(
                    "SELECT * FROM events WHERE scope=? AND kind='feedback' ORDER BY seq DESC",
                    (self.scope,),
                )
                if json.loads(e["data"])["reply_to"] == action
            ),
            None,
        )
        if (prior and (prior["eid"] != replaces or prior["occurred"] > at)) or (not prior and replaces):
            raise ValueError("纠正必须准确指向上一条反馈")
        received = at if received is None else received
        available = received if available is None else available
        seq = self._append(
            "feedback",
            reply_id,
            at,
            dict(
                reply_to=action,
                decision=data["decision"],
                episode=data["episode"],
                member=member,
                rating=rating,
                goal=goal,
                claimed_actor=actor,
                replaces=replaces,
            ),
            version=row["version"],
            received=received,
            available=available,
        )
        if replaces:
            self._review(("goal", "policy"))
        return seq

    @_atomic
    def register_derivative(self, asset, purpose, kind):
        self._check(purpose)
        if purpose not in ("state", "goal", "policy") or kind not in ("dataset", "model"):
            raise ValueError("派生产物类型不符")
        uid(asset)
        if self.db.execute(
            "SELECT 1 FROM uses WHERE asset=? AND scope<>?", (asset, self.scope)
        ).fetchone():
            raise PermissionError("家庭隔离，不允许跨作用域合并")
        self.db.execute(
            "INSERT INTO uses(asset,scope,purpose,kind) VALUES(?,?,?,?)",
            (asset, self.scope, purpose, kind),
        )

    def _review(self, purposes):
        self.db.executemany(
            "UPDATE uses SET review=1 WHERE scope=? AND purpose=?", [(self.scope, p) for p in purposes]
        )

    def revoke(self, purpose=None):
        if purpose is not None and purpose not in PURPOSES:
            raise ValueError("用途不属于此授权")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            # Read the committed grant under the same write lock as the
            # narrowing update. A stale handle must never add purposes back.
            current = _stored_grant(self.db, self.scope)
            updated = None
            if current is not None:
                if purpose is not None and purpose not in current.purposes:
                    self._discard(current)
                    return
                remaining = tuple(p for p in current.purposes if purpose is not None and p != purpose)
                self._review((purpose,) if purpose is not None else current.purposes)
                if remaining:
                    updated = replace(current, purposes=remaining)
                    self.db.execute(
                        "UPDATE grants SET policy=? WHERE id=?",
                        (dump(asdict(updated)), self.scope),
                    )
                    if not set(remaining) & {"goal", "policy", "replay"}:
                        self.db.execute(
                            "DELETE FROM events WHERE scope=? AND kind='feedback'", (self.scope,)
                        )
                else:
                    self.db.execute("DELETE FROM events WHERE scope=?", (self.scope,))
                    self.db.execute(
                        "UPDATE grants SET policy=NULL,home='',person='' WHERE id=?", (self.scope,)
                    )
            with _readers:
                peers = [w for w in _live if w.scope == self.scope and w.path == self.path]
            for peer in peers:
                peer._discard(updated)

    def expire(self):
        if self.clock() >= self.policy.expires:
            self.revoke()
            return True
        return False
