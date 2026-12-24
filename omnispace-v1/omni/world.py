"""Read-only Object projection over ha-dev v1 geometry and an allowlisted registry.

Times in the local journal are integer UTC seconds. Entity IDs are addresses,
never identities. A lineage identifies a measurement chain, not a panel.
"""

from __future__ import annotations

import importlib.util
import math
from dataclasses import asdict, dataclass, replace
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
COMPONENT = ROOT / "ha-dev/custom_components/quanyu_zhilian"
MASTER = "room:master"
BATH = "room:bath2"
LIVING = "room:living"


@cache
def _module(name: str):
    path = COMPONENT / f"{name}.py"
    spec = importlib.util.spec_from_file_location("qyzl_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def seed():
    model = _module("spatial_model").editable_seed()
    for space in model["spaces"]:
        if space["type"] == "room":
            space["ha"]["area_id"] = space["key"]
    _module("spatial_model").validate_model(model)
    return model


@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    name: str
    parent: str | None
    area: str | None = None


@dataclass(frozen=True)
class Edge:
    source: str
    relation: str
    target: str


@dataclass(frozen=True)
class Binding:
    """Attribute channels may share one registry identity and one HA address."""

    node: str
    feature: str
    entity: str
    platform: str
    uid: str | None
    lineage: str
    ttl: int = 120
    attribute: str = "state"
    target: str | None = None
    unit: str | None = None
    actions: tuple[str, ...] = ()
    verifies: tuple[str, ...] = ()
    online: bool = True
    verified: bool = True
    derived: bool = False

    @property
    def registry(self):
        return (self.entity.split(".")[0], self.platform, self.uid)

    @property
    def trusted(self):
        return bool(self.verified and self.uid and self.platform and self.lineage)

    @property
    def slot(self):
        return (self.target or self.node, self.feature)

    @property
    def address(self):
        return self.entity, self.attribute


@dataclass(frozen=True)
class Sample:
    event_id: str
    home: str
    version: int
    entity: str
    registry: tuple
    value: Any
    occurred_at: int | float
    received_at: int | float
    available_at: int | float | None
    observed_at: int | float | None
    unit: str | None = None
    quality: str = "valid"
    attribute: str = "state"
    baseline: bool = False

    def visible(self, cutoff: int | float):
        for stamp in (self.occurred_at, self.received_at, self.available_at, cutoff):
            if not _timestamp(stamp):
                return False
        if self.observed_at is not None and not _timestamp(self.observed_at):
            return False
        return (
            self.available_at is not None
            and self.available_at <= cutoff
            and self.occurred_at <= cutoff
            and self.received_at <= cutoff
            and (self.observed_at is None or self.observed_at <= cutoff)
        )


def _timestamp(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


@dataclass(frozen=True)
class Fact:
    value: Any
    validity: str
    evidence: tuple[dict, ...] = ()
    unit: str | None = None

    @property
    def valid(self):
        return self.validity == "valid"


def normalize(feature, value, unit):
    """Normalize only units whose meaning is known; reject assumptions and NaN."""
    if feature in ("temperature", "setpoint", "humidity", "power"):
        if isinstance(value, bool):
            raise ValueError("布尔量不能作为读数")
        v = float(value)
        if not math.isfinite(v):
            raise ValueError("非有限读数")
        if feature == "humidity" and unit == "%" and 0 <= v <= 100:
            return v, "%"
        if feature == "power" and unit in ("W", "kW") and v >= 0:
            watts = v * (1000 if unit == "kW" else 1)
            if math.isfinite(watts):
                return watts, "W"
        if feature in ("temperature", "setpoint") and unit in ("°C", "°F", "K"):
            return round({"°C": v, "°F": (v - 32) / 1.8, "K": v - 273.15}[unit], 4), "°C"
    elif feature in ("occupied", "water", "heating", "drying", "playing", "light", "vent", "mist"):
        if type(value) is bool:
            return value, None
        if value in ("on", "off") or (feature == "playing" and value in ("playing", "idle", "paused")):
            return value in ("on", "playing"), None
    elif feature == "mode" and value in ("heat", "dry", "off", "cool", "fan_only", "auto"):
        return value, None
    raise ValueError("未知状态或单位")


@dataclass(frozen=True)
class Graph:
    home: str
    version: int
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    bindings: tuple[Binding, ...]

    def __post_init__(self):
        nodes = {x.id: x for x in self.nodes}
        if (
            len(nodes) != len(self.nodes)
            or type(self.version) is not int
            or self.version < 1
            or not isinstance(self.home, str)
            or not self.home
        ):
            raise ValueError("对象冲突或版本错误")
        for node in self.nodes:
            visited = {node.id}
            parent = node.parent
            while parent is not None:
                if parent in visited or parent not in nodes:
                    raise ValueError("对象从属关系无效")
                visited.add(parent)
                parent = nodes[parent].parent
        if any(e.source not in nodes or e.target not in nodes for e in self.edges):
            raise ValueError("关系端点不存在")
        seen = {}
        registry = {}
        owners = {}
        for b in self.bindings:
            if (
                b.node not in nodes
                or b.slot[0] not in nodes
                or type(b.ttl) is not int
                or b.ttl < 1
                or any(type(v) is not bool for v in (b.online, b.verified, b.derived))
                or any(
                    not isinstance(v, tuple) or any(type(k) is not str or not k for k in v)
                    for v in (b.actions, b.verifies)
                )
                or any(
                    not isinstance(v, str)
                    for v in (b.lineage, b.platform, b.entity, b.attribute, b.feature)
                )
                or (b.uid is not None and not isinstance(b.uid, str))
            ):
                raise ValueError("无效的观测绑定")
            if b.address in seen or "." not in b.entity:
                raise ValueError("访问地址重复或无效")
            if b.trusted and registry.setdefault(b.registry, b.entity) != b.entity:
                raise ValueError("注册身份有多个访问地址")
            if owners.setdefault(b.entity, (b.registry, b.node)) != (b.registry, b.node):
                raise ValueError("同一实体的所有者不一致")
            seen[b.address] = b

    def node(self, key):
        return next(n for n in self.nodes if n.id == key)

    def related(self, key, relation):
        return tuple(e.target for e in self.edges if e.source == key and e.relation == relation)

    def targets(self, room, capability, support=None):
        # Count *all* candidates before checking health. Never pick the last online one.
        return tuple(
            b
            for b in self.bindings
            if capability in b.actions
            and self.node(b.node).parent == room
            and (not support or support in self.related(b.node, "on"))
        )

    def lookup(self, entity, attribute="state"):
        return next((b for b in self.bindings if b.address == (entity, attribute)), None)

    def as_dict(self):
        return asdict(self)

    @classmethod
    def restore(cls, data):
        return cls(
            data["home"],
            data["version"],
            tuple(Node(**r) for r in data["nodes"]),
            tuple(Edge(**r) for r in data["edges"]),
            tuple(
                Binding(**(r | {"actions": tuple(r["actions"]), "verifies": tuple(r["verifies"])}))
                for r in data["bindings"]
            ),
        )

    def fact(self, samples, obj, feature, cutoff):
        bindings = {b.address: b for b in self.bindings if b.slot == (obj, feature)}
        latest = {}
        for s in samples:
            b = bindings.get((s.entity, s.attribute))
            if (
                not b
                or s.home != self.home
                or type(s.version) is not int
                or s.version != self.version
                or not isinstance(s.registry, (tuple, list))
                or b.registry != tuple(s.registry)
                or not s.visible(cutoff)
            ):
                continue
            # Relay and transport clocks determine visibility. Two reports of the
            # same physical instant cannot settle a disagreement by arriving later.
            stamp = s.observed_at if s.observed_at is not None else s.occurred_at
            if b not in latest or stamp > latest[b][0]:
                latest[b] = (stamp, [s])
            elif stamp == latest[b][0]:
                latest[b][1].append(s)

        evidence = []
        readings = {}
        reasons = []
        ambiguous = False
        for b in sorted(
            bindings.values(), key=lambda item: (item.derived, item.entity, item.attribute)
        ):
            if b not in latest:
                reasons.append("missing")
                continue
            tied = sorted(
                latest[b][1],
                key=lambda s: (s.received_at, s.available_at, s.occurred_at, str(s.event_id)),
            )
            valid = 0
            for s in tied:
                quality = s.quality
                if type(s.baseline) is not bool or not (
                    (s.observed_at is None or s.observed_at <= s.occurred_at)
                    and s.occurred_at <= s.received_at <= s.available_at
                ):
                    quality = "invalid"
                elif not b.trusted:
                    quality = "unverified"
                elif not b.online or (
                    quality != "invalid" and s.value in ("unavailable", "unknown", None)
                ):
                    quality = "missing"
                elif s.observed_at is None and quality == "valid":
                    quality = "unsampled"
                elif s.observed_at is not None and cutoff - s.observed_at > b.ttl:
                    quality = "stale"
                elif b.derived and quality == "valid":
                    quality = "assumed"
                try:
                    value, unit = normalize(feature, s.value, s.unit)
                except (TypeError, ValueError, OverflowError):
                    if quality == "valid":
                        quality = "invalid"
                row = asdict(s) | {
                    "source_ref": b.node,
                    "lineage": b.lineage,
                    "validity": quality,
                    "ttl": b.ttl,
                    "feature_key": feature,
                    "object_id": obj,
                    "duplicate": b.lineage in readings,
                }
                evidence.append(row)
                if quality == "valid":
                    readings.setdefault(b.lineage, set()).add((value, unit))
                    valid += 1
                else:
                    reasons.append(quality)
            # A validity disagreement on one binding also needs a fresh sample.
            ambiguous |= 0 < valid < len(tied)
        values = set().union(*readings.values())
        if len(values) == 1 and not ambiguous:
            value, unit = next(iter(values))
            return Fact(value, "valid", tuple(evidence), unit)
        return Fact(
            None,
            "conflict" if values else next((q for q in reasons if q != "missing"), "missing"),
            tuple(evidence),
        )


def project(home, version, model, bindings=(), house=None, devices=None):
    """Use either ha-dev's project_house output or a local registry fixture.

    No changes to the spatial model. A live inventory alone does not grant a
    device a capability. Bindings must be supplied by the trusted adapter.
    """
    _module("spatial_model").validate_model(model)
    nodes = {}
    links = set()

    def add(node):
        if node.id in nodes:
            raise ValueError(f"对象身份冲突 {node.id}")
        nodes[node.id] = node
        if node.parent:
            links.add(Edge(node.id, "in", node.parent))

    add(Node("home/" + home, "home", "家", None))
    for space in model["spaces"]:
        add(
            Node(
                space["id"],
                space["type"],
                space["name"],
                space["parent_id"] or "home/" + home,
                space["ha"].get("area_id"),
            )
        )
    for item in model.get("items", []):
        add(Node(item["id"], "item", item["name"], item["space_id"]))
    for obj in model["objects"]:
        add(Node(obj["id"], obj["type"], obj["name"], obj["space_id"], obj["ha"].get("area_id")))
    rooms = {key for key, n in nodes.items() if n.kind == "room"}
    if house is None:
        geometry = _module("spatial_model").structure(model)
        plan = model["metadata"].get("plan_geometry", {})
        if plan.get("revision") == "mercado-type-a-p1-r4" and not geometry:
            geometry = _module("reference").reference_nodes(plan, {r: {} for r in rooms})
    else:
        geometry = house["nodes"]
    for k, row in geometry.items():
        if row["type"] in ("room", "ha_device"):
            continue
        members = tuple(row.get("room_ids", []))
        if k not in nodes:
            add(Node(k, row["type"], row["name"], members[0] if len(members) == 1 else None))
        for r in members:
            links.add(Edge(k, "in", r))
            if row["type"] == "door":
                for other in set(members) - {r}:
                    links.add(Edge(r, "connected", other))
            if row["type"] in ("wall", "door") and len(members) == 2:
                links.add(Edge(r, "adjacent", next(m for m in members if m != r)))
    if house is not None:
        devices = {}
        for key, node in house["nodes"].items():
            if node["type"] == "ha_device":
                devices[key] = (node["name"], node["frame"])
                if node.get("placement_valid") and node.get("on_item_id"):
                    links.add(Edge(key, "on", node["on_item_id"]))
    for key, (name, room) in (devices or {}).items():
        if room not in rooms:
            raise ValueError("设备必须有已知房间")
        add(Node(key, "ha_device", name, room, nodes[room].area))
    if house is None:
        for placement in model.get("placements", []):
            key = "ha/" + placement["device_id"]
            support = placement.get("on_item_id")
            if support and key in nodes and nodes[key].parent == nodes[support].parent:
                links.add(Edge(key, "on", support))
    for b in bindings:
        if house is not None:
            registry = house["nodes"].get(b.node, {}).get("ha") or {}
            if b.entity not in registry.get("entity_ids", ()):
                raise ValueError("实体不属于绑定设备")
        if b.target:
            links.add(Edge(b.node, "measures", b.target))
    return Graph(
        home,
        version,
        tuple(nodes.values()),
        tuple(sorted(links, key=lambda e: (e.source, e.relation, e.target))),
        tuple(bindings),
    )


@cache
def residence():
    return project("lab", 1, seed())


def with_devices(graph, version, inventory, bindings):
    """Install an isolated device overlay without migrating the ha-dev model."""
    nodes = list(graph.nodes)
    edges = set(graph.edges)
    for key, (label, room) in inventory.items():
        nodes.append(Node(key, "ha_device", label, room, graph.node(room).area))
        edges.add(Edge(key, "in", room))
    for b in bindings:
        if b.target:
            edges.add(Edge(b.node, "measures", b.target))
    return replace(
        graph,
        version=version,
        nodes=tuple(nodes),
        bindings=tuple(bindings),
        edges=tuple(sorted(edges, key=lambda e: (e.source, e.relation, e.target))),
    )
