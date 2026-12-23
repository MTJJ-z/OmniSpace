"""Time-cut Object lookups shared by the local browser and inspector.

The graph stays restorable. An observation is keyed by its semantic target
and feature, with separate binding indexes for the physical sources.
"""

from __future__ import annotations

from dataclasses import asdict

from . import week
from .bedroom import house
from .replay import Snapshot
from .world import Binding, Sample


def identity(b: Binding):
    return {"node": b.node, "entity": b.entity, "registry": b.registry, "lineage": b.lineage}


def _transition(at, old, new, version, target):
    if not old.trusted or not new.trusted:
        kind = "unknown"
    elif old.registry != new.registry or old.node != new.node:
        kind = "replacement"
    elif old.address != new.address:
        kind = "rename"
    else:
        kind = "unchanged"
    return dict(
        kind=kind, at=at, before=identity(old), after=identity(new), version=version, object_id=target
    )


def catalogue(snap: Snapshot, *, source, revision=0, changes=()):
    graph = snap.graph
    slots = {}
    lineages = {}
    for i, binding in enumerate(graph.bindings):
        slots.setdefault(binding.slot, []).append(i)
        if binding.lineage:
            lineages.setdefault(binding.lineage, []).append(i)
    channels = []
    for index, b in enumerate(graph.bindings):
        siblings = [i for i in lineages.get(b.lineage, ()) if i != index]
        channels.append(dict(registry=b.registry, trusted=b.trusted, related=siblings))
    observations = []
    for (obj, key), indexes in slots.items():
        fact = snap.fact(obj, key)
        observations.append(dict(object_id=obj, feature_key=key, channels=indexes, **asdict(fact)))
    return graph.as_dict() | dict(
        at=snap.at,
        revision=revision,
        source=source,
        channels=channels,
        observations=observations,
        changes=[r for r in changes if r["at"] <= snap.at and r["version"] <= graph.version],
    )


def bedroom(room, revision=0):
    site = room["site"]
    graph = house(site)
    samples = tuple(Sample(**s) for s in site["samples"])
    snap = Snapshot(graph, room["now"], len(samples), samples, ())
    events = (room["task"] or {}).get("events", ())
    current = graph.lookup(site["entity"])
    changes = []
    if current:
        # Use the original, recorded candidates, never reconstruct yesterday's
        # identity from today's entity_id. A missing candidate is not evidence.
        candidates = ()
        for event in events:
            if "snapshot" in event:
                candidates = event["snapshot"]["targets"]
            if event["kind"] in ("rename", "swap") and event["version"] == graph.version:
                previous = next((r for r in candidates if r["node"] == event["previous"]), None)
                if previous:
                    changes.append(
                        _transition(
                            event["at"], Binding(**previous), current, graph.version, current.node
                        )
                    )
    return catalogue(snap, source="bedroom", revision=revision, changes=changes)


def replay(state, revision=0):
    snap = week.snapshot(state, state["day"], state["now"])
    changes = []
    for event in state.get("replacements", ()):
        if event["at"] > snap.at:
            break
        v = event["version"]
        old = week.space(v - 1).lookup("switch.bath_heat")
        current = week.space(v).lookup("switch.bath_heat")
        changes.append(_transition(event["at"], old, current, v, week.HEATER))
    return catalogue(snap, source="replay", revision=revision, changes=changes)


def select(data, key):
    node = next(n for n in data["nodes"] if n["id"] == key)
    bindings = data["bindings"]
    indices = [i for i, b in enumerate(bindings) if key in (b["node"], b["target"])]
    observations = []
    for fact in data["observations"]:
        if fact["object_id"] != key and not set(indices).intersection(fact["channels"]):
            continue
        # A contributing probe may be one of several conflicting sources.
        # Do not report the aggregate as the probe's own independent reading.
        sources = [bindings[i] | data["channels"][i] for i in fact["channels"]]
        observations.append(
            {k: v for k, v in fact.items() if k != "channels"}
            | {"sources": [{k: v for k, v in b.items() if k != "related"} for b in sources]}
        )
    return dict(
        home=data["home"],
        topology_version=data["version"],
        at=data["at"],
        object=node,
        relations=[e for e in data["edges"] if key in (e["source"], e["target"])],
        bindings=[bindings[i] for i in indices],
        observations=observations,
        changes=[r for r in data["changes"] if key in (r["object_id"], r["after"]["node"])],
    )
