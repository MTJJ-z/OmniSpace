"""Pure time-cut reads over a read-only SQLite connection, without any HA client."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from .journal import PURPOSES, RATINGS, connect, grant_for, last_seq, seconds, timestamps, topology
from .world import Fact, Graph, Sample

# Whole chains are excluded, even in earlier hidden-state inputs. Power can
# expose the target despite coming from a physically independent meter.
LEAKY_FEATURES = frozenset({"heating", "mode", "power", "setpoint"})


@dataclass(frozen=True)
class Snapshot:
    graph: Graph
    at: int | float
    mark: int
    samples: tuple[Sample, ...]
    gaps: tuple[dict, ...]

    def fact(self, obj, feature):
        f = self.graph.fact(self.samples, obj, feature, self.at)
        if f.valid:
            valid = [r for r in f.evidence if r["validity"] == "valid"]
            if any(g["until"] >= min(r["observed_at"] for r in valid) for g in self.gaps):
                return Fact(None, "gap", f.evidence, f.unit)
        return f

    def facts(self):
        slots = sorted({b.slot for b in self.graph.bindings})
        return {f"{o}/{feature}": asdict(self.fact(o, feature)) for o, feature in slots}

    def mask_heating(self):
        banned = {b.lineage for b in self.graph.bindings if b.feature in LEAKY_FEATURES}
        return tuple(
            s
            for s in self.samples
            if (b := self.graph.lookup(s.entity, s.attribute))
            and b.lineage not in banned
            and not b.derived
        )


class Replay:
    """Authorizations apply at read time too. Snapshots are never written back."""

    def __init__(self, path, scope, purpose, clock):
        if purpose not in PURPOSES:
            raise PermissionError("用途未登记")
        self.db = connect(path, read_only=True)
        self.purpose = purpose
        self.scope = scope
        self.clock = clock
        try:
            self._check()
        except Exception:
            self.db.close()
            raise

    def _check(self, *purposes):
        if purposes and self.purpose not in purposes:
            raise PermissionError("该接口未授权给此用途")
        return grant_for(self.db, self.scope, self.clock(), self.purpose)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def _rows(self, kind, at, mark=None):
        timestamps(at)
        if at > self.clock():
            raise ValueError("不能读取未来")
        mark = last_seq(self.db, self.scope) if mark is None else mark
        return self.db.execute(
            """SELECT * FROM events WHERE scope=? AND kind=? AND seq<=?
            AND occurred<=? AND received<=? AND available<=? ORDER BY seq""",
            (self.scope, kind, mark, at, at, at),
        )

    def _snapshot(self, at, mark=None, version=None):
        timestamps(at)
        if at > self.clock():
            raise ValueError("不能读取未来")
        mark = last_seq(self.db, self.scope) if mark is None else mark
        graph = topology(self.db, self.scope, at, mark, version)
        samples = tuple(
            Sample(**row)
            for e in self._rows("sample", at, mark)
            if e["version"] == graph.version and (row := json.loads(e["data"])["sample"])
        )
        gaps = tuple(
            {"from": r["occurred"], **json.loads(r["data"])} for r in self._rows("gap", at, mark)
        )
        return Snapshot(graph, at, mark, samples, gaps)

    def live(self, at):
        self._check("replay")
        return self._snapshot(at)

    def evidence(self, at):
        self._check("replay")
        return [
            {
                "seq": r["seq"],
                "version": r["version"],
                "occurred": r["occurred"],
                "received": r["received"],
                "available": r["available"],
                **json.loads(r["data"]),
            }
            for r in self._rows("sample", at)
        ]

    def _decision(self, id, at):
        row = next((r for r in self._rows("decision", at) if r["eid"] == id), None)
        if not row:
            raise ValueError("判断尚不可见")
        return row, json.loads(row["data"])

    def before(self, id, at, seconds_ago=0):
        """A feature-only cut. Do not use a later version or a later arrival."""
        self._check("state")
        seconds(seconds_ago)
        row, info = self._decision(id, at)
        snap = self._snapshot(row["occurred"] - seconds_ago, info["mark"])
        if snap.graph.version != row["version"]:
            raise ValueError("旧绑定的帧不可拼接")
        return snap

    def decision(self, id, at):
        self._check("replay")
        row, info = self._decision(id, at)
        snap = self._snapshot(row["occurred"], info["mark"], row["version"])
        return {
            "id": id,
            "at": snap.at,
            "version": snap.graph.version,
            **info,
            "facts": snap.facts(),
            "gaps": list(snap.gaps),
            **self._outcome(id, at, info),
        }

    def _outcome(self, id, at, info):
        def matching(kind):
            for r in self._rows(kind, at):
                body = json.loads(r["data"])
                if body["decision"] == id:
                    yield dict(id=r["eid"], at=r["occurred"], available=r["available"], **body)

        act = next(matching("attempt"), None)
        replies = list(matching("feedback"))
        last = replies[-1] if replies else None
        delivery = act["delivery"] if act else None
        if not info["ran"]:
            branch = "not_run"
        elif info["choice"] in ("quiet", "wait", "suggest"):
            branch = info["choice"]
        elif not act:
            branch = "not_attempted"
        elif delivery in ("not_sent", "failed"):
            branch = delivery
        elif not last:
            branch = "unanswered"
        elif last["rating"] == "withdrawn":
            branch = "withdrawn"
        else:
            branch = "answered"
        return dict(
            branch=branch,
            attempt=act,
            feedback=last,
            reward=RATINGS[last["rating"]] if last else None,
            goal=last["goal"] if last and last["goal"] != "unknown" else None,
        )

    def episodes(self, at):
        self._check("replay")
        return [self.decision(row["eid"], at) for row in self._rows("decision", at)]

    def _label(self, snap, obj, feature, horizon, as_of):
        seconds(horizon)
        at = snap.at + horizon
        if as_of < at:
            return {"value": None, "reason": "incomplete"}
        try:
            future = self._snapshot(at)
        except ValueError:
            return {"value": None, "reason": "unknown_topology"}
        if future.graph.version != snap.graph.version:
            return {"value": None, "reason": "rebound"}
        if any(g["until"] >= snap.at for g in future.gaps):
            return {"value": None, "reason": "gap"}
        f = future.fact(obj, feature)
        evidence = [
            r
            for r in f.evidence
            if r["validity"] == "valid"
            and not r["baseline"]
            and (not horizon or r["observed_at"] > snap.at)
        ]
        if not f.valid or not evidence:
            return {"value": None, "reason": f.validity if not f.valid else "no_new_sample"}
        return {"value": f.value, "reason": "verified", "events": [r["event_id"] for r in evidence]}

    def sample(self, id, as_of, *, obj=None, feature=None, horizon=0, typical=False):
        """Return a purpose-specific row, keeping the decision inputs separate from labels."""
        policy = self._check("state", "goal", "policy")
        row, d = self._decision(id, as_of)
        snap = self._snapshot(row["occurred"], d["mark"], row["version"])
        common = {
            "scope": self.scope,
            "origin": policy.origin,
            "episode": d["episode"],
            "decision": id,
            "at": snap.at,
            "as_of": as_of,
            "cursor": snap.mark,
            "version": row["version"],
            "transform": d["transform"],
            "label_version": "evidence-v1",
        }
        actual = self._outcome(id, as_of, d)
        if self.purpose == "state":
            if (obj, feature) not in {b.slot for b in snap.graph.bindings}:
                raise PermissionError("未获该通道授权")
            if typical and (feature != "heating" or horizon != 0):
                raise ValueError("典型任务仅支持当前取暖")
            if not typical and horizon <= 0:
                raise ValueError("未来任务需要正时距")
            inputs = snap.mask_heating() if typical else snap.samples
            # A later intervention is a censoring marker, not evidence of the
            # unobserved trajectory without intervention.
            stop = next(
                (
                    r["occurred"]
                    for r in self._rows("attempt", as_of)
                    if (a := json.loads(r["data"]))["episode"] == d["episode"]
                    and a["delivery"] in ("read", "delivered")
                    and a["decision"] != id
                    and snap.at <= r["occurred"] <= snap.at + horizon
                ),
                None,
            )
            label = self._label(snap, obj, feature, horizon, as_of)
            if stop is not None:
                label = {"value": None, "reason": "intervention"}
            return common | {
                "inputs": [asdict(s) for s in inputs],
                "chosen": None if typical else d["choice"],
                "horizon": horizon,
                "actual_attempt": None if typical else actual["attempt"],
                "stop": stop,
                "label": label,
            }
        feedback = actual["feedback"]
        label_at = feedback["available"] if feedback else None
        inputs = snap.facts()
        if self.purpose == "goal":
            return common | {
                "inputs": inputs,
                "goal": actual["goal"],
                "available": label_at,
                "reply_to": feedback["reply_to"] if feedback else None,
            }
        return common | {
            "inputs": inputs,
            "policy": d["policy"],
            "options": d["options"],
            "choice": d["choice"],
            "probability": d["probability"],
            "branch": actual["branch"],
            "reward": actual["reward"],
            "available": label_at,
            "action": actual["attempt"],
            "ran": d["ran"],
        }

    def review(self):
        self._check()
        return [
            dict(row)
            for row in self.db.execute(
                "SELECT asset,kind,review FROM uses WHERE scope=? AND purpose=?",
                (self.scope, self.purpose),
            )
        ]
