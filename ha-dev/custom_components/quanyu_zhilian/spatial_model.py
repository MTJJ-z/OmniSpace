"""Versioned spatial model contract and validation.

This module is deliberately independent of Home Assistant so the schema and
storage behavior can be exercised on a development machine.
"""

from __future__ import annotations

import copy
import json
import re
from asyncio import Lock
from datetime import datetime
from functools import cache
from math import cos, pi, sin
from pathlib import Path
from typing import Any

MODEL_SCHEMA_VERSION = "quanyu.spatial-model/v1"
MODEL_RESPONSE_VERSION = "quanyu.spatial-model-response/v1"
SPATIAL_STORE_KEY = "quanyu_zhilian.spatial_model"
ENTITY_ID = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
NODE_ID = re.compile(r"[a-z0-9][a-z0-9._:-]*")
SPACE_KEY = re.compile(r"[a-z0-9][a-z0-9._-]*")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})")
COORDINATE_SYSTEM = {
    "handedness": "right",
    "up_axis": "Y",
    "length_unit": "m",
    "angle_unit": "rad",
    "rotation_order": "XYZ",
    "transform_space": "parent-local",
}
FIXTURE_PATH = Path(__file__).parent / "data" / "spatial-model.fixture.json"


class SpatialModelError(ValueError):
    """The model violates the current spatial model contract."""


class SpatialModelWriteError(RuntimeError):
    """The Store could not confirm the requested model on disk."""


def _vector(value: Any, field: str, *, positive: bool = False) -> None:
    if (
        not isinstance(value, list)
        or len(value) != 3
        or any(type(part) not in (int, float) or not -1e6 <= part <= 1e6 for part in value)
    ):
        raise SpatialModelError(f"{field} must contain three finite numbers between -1000000 and 1000000")
    if positive and any(part <= 0 for part in value):
        raise SpatialModelError(f"{field} values must be positive")


def empty_model():
    return {
        "schema_version": MODEL_SCHEMA_VERSION,
        "model_id": "quanyu.home.empty.v1",
        "coordinate_system": COORDINATE_SYSTEM.copy(),
        "spaces": [{
            "id": "floor:main",
            "key": "main",
            "type": "floor",
            "name": "空间模型待配置",
            "parent_id": None,
            "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0]},
            "size": [1, 2.6, 1],
            "resource_id": None,
            "ha": {},
        }],
        "objects": [],
        "resources": [],
        "metadata": {
            "name": "Home Assistant 空间孪生",
            "origin": "production",
            "updated_at": "1970-01-01T00:00:00Z",
            "description": "空的正式模型骨架；须导入经过测绘或配置的空间与对象数据。",
        },
    }


EDITABLE_ID = "quanyu.mercado.editable"
ORIGINAL_ID = "quanyu.real-floorplan.mercado-type-a.v1"


@cache
def _original():
    """Private source, preloaded off the HA event loop. Never expose by reference."""
    path = FIXTURE_PATH.with_name("residential-approval.fixture.json")
    return json.loads(path.read_text(encoding="utf-8"))


def editable_seed():
    model = copy.deepcopy(_original())
    model["model_id"] = EDITABLE_ID
    model["placements"] = []
    model["items"] = [
        dict(
            id=row["id"], name=row["asset_node"], kind=row["kind"],
            space_id=row["space_id"], position=row["transform"]["position"].copy(),
            size=row["size_m"].copy(), yaw=row["rotation_y"],
        )
        for row in model["metadata"]["plan_geometry"]["furniture_reference"]
    ]
    return model


def _same(a, b):
    """JSON equality across browser number round trips, keeping booleans distinct."""
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def can_create(model):
    return _same(model, empty_model()) or _same(model, _original())


def validate_bound_areas(model, lookup):
    areas = [r["ha"]["area_id"] for r in model["spaces"] if "area_id" in r["ha"]]
    if len(areas) != len(set(areas)) or any(not lookup(key) for key in areas):
        raise SpatialModelError("Mercado bindings require distinct existing HA areas")


def _editable_source(model, spaces, items):
    source = _original()
    plan = source["metadata"]["plan_geometry"]
    fixed = {k: v for k, v in model.items() if k not in ("items", "placements")}
    fixed["model_id"] = ORIGINAL_ID
    fixed["spaces"] = [r | {"ha": {}} if r["type"] == "room" else r for r in spaces.values()]
    fixed["metadata"] = model["metadata"] | {"updated_at": source["metadata"]["updated_at"]}
    if not _same(fixed, source):
        raise SpatialModelError("Mercado reference and structure are read-only")
    rows = {row["id"]: row for row in plan["furniture_reference"]}
    if items.keys() != rows.keys():
        raise SpatialModelError("Mercado needs all original furniture identities")
    for key, item in items.items():
        row = rows[key]
        if (not {"position", "size", "yaw"} <= item.keys()
                or item.get("space_id") != row["space_id"] or item.get("kind") != row["kind"]):
            raise SpatialModelError("invalid Mercado furniture identity or pose")
    return rows


def _contains(polygon, x, z, w, d, angle):
    """R4 orthogonal polygon. Center inside and no edge enters the open footprint."""
    inside = False
    c, s = cos(angle), sin(angle)
    for (u, v), (a, b) in zip(polygon, polygon[1:] + polygon[:1], strict=True):
        if (v > z) != (b > z) and x < u:
            inside = not inside
        # Segment vs rotated rectangle: separating axes are the edge normal
        # and both local box axes. Touching an edge is permitted.
        dx, dz = (u + a) / 2 - x, (v + b) / 2 - z
        ex, ez = abs(u - a) / 2, abs(v - b) / 2
        if (abs(dx) < ex + (abs(c)*w + abs(s)*d)/2 - 1e-8
                and abs(dz) < ez + (abs(s)*w + abs(c)*d)/2 - 1e-8
                and abs(dx*c - dz*s) < w/2 + ex*abs(c) + ez*abs(s) - 1e-8
                and abs(dx*s + dz*c) < d/2 + ex*abs(s) + ez*abs(c) - 1e-8):
            return False
    return inside


def check_mercado_pose(node, room, original=None):
    """Only the exact untouched source pose may retain tracing overhangs."""
    check_geometry(node)
    if original and (node["position"] == original["transform"]["position"]
                     and node["size"] == original["size_m"] and node["yaw"] == original["rotation_y"]):
        return
    if node.get("position") is None:
        return
    plan = _original()["metadata"]["plan_geometry"]
    key = room["id"]
    main = plan["room_polygons"].get(key, plan["balcony"]["boundary_world_xz"])
    polygons = [main, *plan["room_annexes"].get(key, [])]
    x, y, z = node["position"]
    ox, _, oz = room["transform"]["position"]
    w, h, d = node.get("size", [0, 0, 0])
    if y < 0 or y + h > room["size"][1] + 1e-8 or not any(
        _contains(poly, x + ox, z + oz, w, d, node.get("yaw", 0)) for poly in polygons
    ):
        raise SpatialModelError("geometry outside room")


def surface_shape(model, item):
    # Only this r4 asset has a verified oval oak top.
    if model["model_id"] == EDITABLE_ID and item["id"] == "furniture:living-table":
        return "ellipse"
    return "rectangle"


def outside_oval(model, item, offset):
    if not offset or surface_shape(model, item) != "ellipse":
        return False
    w, _, d = item["size"]
    x, z = offset
    u, v = 2*x/w, 2*z/d
    return u*u + v*v > 1 + 1e-12


def validate_model(model: Any, *, stored=False) -> dict[str, Any]:
    """Validate structure, references, tree shape, and transform conventions."""
    if not isinstance(model, dict):
        raise SpatialModelError("model must be an object")
    if model.get("schema_version") != MODEL_SCHEMA_VERSION:
        raise SpatialModelError(f"unsupported schema_version: {model.get('schema_version')!r}")
    coordinate = model.get("coordinate_system")
    if coordinate != COORDINATE_SYSTEM:
        raise SpatialModelError("coordinate_system does not match the v1 contract")
    _require_keys(model, {"schema_version", "model_id", "coordinate_system", "spaces", "objects", "resources", "metadata", "items", "placements", "walls", "openings"}, "model")
    if not isinstance(model.get("model_id"), str) or not model["model_id"]:
        raise SpatialModelError("model_id must be a non-empty string")
    metadata = model.get("metadata")
    if not isinstance(metadata, dict) or metadata.get("origin") not in ("production", "demo_fixture"):
        raise SpatialModelError("metadata must identify production or demo_fixture origin")
    if not isinstance(metadata.get("name"), str) or not metadata["name"]:
        raise SpatialModelError("metadata.name must be a non-empty string")
    _require_keys(metadata, {"name", "origin", "updated_at", "description", "plan_geometry",
                             "device_models", "air_demo", "scene_rule"}, "metadata")
    if "device_models" in metadata:
        models = metadata["device_models"]
        if not isinstance(models, dict) or any(
            not isinstance(key, str) or not key or kind not in ("sensor", "lamp", "humidifier")
            for key, kind in models.items()
        ):
            raise SpatialModelError("Invalid device model reference")
    if "air_demo" in metadata or "scene_rule" in metadata:
        if not (
            metadata["origin"] == "demo_fixture"
            and model["model_id"] == "quanyu.air"
            and metadata.get("air_demo") is True
            and metadata.get("scene_rule") == "automation.qyzl_air"
        ):
            raise SpatialModelError("Air demo requires the isolated living room fixture")
    if "plan_geometry" in metadata and not isinstance(metadata["plan_geometry"], dict):
        raise SpatialModelError("metadata.plan_geometry must be a spatial geometry object")
    if "description" in metadata and not isinstance(metadata["description"], str):
        raise SpatialModelError("metadata.description must be a string")
    try:
        timestamp = metadata["updated_at"]
        if not isinstance(timestamp, str) or not TIMESTAMP.fullmatch(timestamp):
            raise ValueError
        datetime.fromisoformat(timestamp.upper())
    except (KeyError, TypeError, ValueError) as error:
        raise SpatialModelError("metadata.updated_at needs a timestamp with timezone") from error

    def unique_rows(key: str) -> dict[str, dict[str, Any]]:
        rows = model.get(key)
        if not isinstance(rows, list):
            raise SpatialModelError(f"{key} must be an array")
        output: dict[str, dict[str, Any]] = {}
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                raise SpatialModelError(f"{key} entries need a non-empty id")
            if row["id"] in output:
                raise SpatialModelError(f"duplicate {key} id: {row['id']}")
            output[row["id"]] = row
        return output

    spaces = unique_rows("spaces")
    objects = unique_rows("objects")
    resources = unique_rows("resources")
    if not spaces:
        raise SpatialModelError("v1 requires at least one space")

    for resource in resources.values():
        _require_keys(resource, {"id", "kind", "uri", "media_type"}, f"resource {resource['id']}")
        if resource.get("kind") not in ("procedural", "gltf"):
            raise SpatialModelError(f"invalid resource kind for {resource['id']}")
        if not isinstance(resource.get("uri"), str) or not resource["uri"]:
            raise SpatialModelError(f"resource {resource['id']} needs a uri")
        if resource["kind"] == "procedural" and not resource["uri"].startswith("quanyu-procedural://"):
            raise SpatialModelError(f"resource {resource['id']} needs a quanyu-procedural URI")
        if "media_type" in resource and not isinstance(resource["media_type"], str):
            raise SpatialModelError(f"resource {resource['id']} media_type must be a string")

    space_keys: set[str] = set()
    for space in spaces.values():
        fields = {"id", "key", "type", "name", "parent_id", "transform", "size", "resource_id", "ha"}
        _validate_node(space, fields)
        if space.get("type") not in ("floor", "room", "zone"):
            raise SpatialModelError(f"invalid space type for {space['id']}")
        key = space.get("key")
        if not isinstance(key, str) or not SPACE_KEY.fullmatch(key) or key in space_keys:
            raise SpatialModelError(f"space {space['id']} needs a unique stable key")
        space_keys.add(key)
        resource_id = space.get("resource_id")
        if resource_id is not None and (not isinstance(resource_id, str) or resource_id not in resources):
            raise SpatialModelError(f"space {space['id']} references missing resource {resource_id}")
        _validate_ha(space, is_device=False)

    roots = []
    for space in spaces.values():
        parent = space.get("parent_id")
        if parent is None:
            roots.append(space["id"])
        elif not isinstance(parent, str) or parent not in spaces:
            raise SpatialModelError(f"space {space['id']} references missing parent {parent}")
    if len(roots) != 1:
        raise SpatialModelError("the space tree must have exactly one root")
    if spaces[roots[0]]["type"] != "floor":
        raise SpatialModelError("the root space must be a floor")
    for space_id in spaces:
        visited: set[str] = set()
        current = space_id
        while current is not None:
            if current in visited:
                raise SpatialModelError(f"space hierarchy cycle at {current}")
            visited.add(current)
            current = spaces[current].get("parent_id")

    entity_owners: dict[str, str] = {}
    for obj in objects.values():
        _validate_node(obj, {"id", "type", "name", "space_id", "transform", "size", "resource_id", "ha"})
        if obj.get("type") != "ha_device":
            raise SpatialModelError(f"unsupported object type for {obj['id']}")
        if not isinstance(obj.get("space_id"), str) or obj["space_id"] not in spaces:
            raise SpatialModelError(f"object {obj['id']} references missing space")
        _validate_ha(obj, is_device=True)
        target_area = spaces[obj["space_id"]]["ha"].get("area_id")
        object_area = obj["ha"].get("area_id")
        if target_area and object_area and target_area != object_area:
            raise SpatialModelError(f"object {obj['id']} HA area differs from its parent space")
        if not isinstance(obj.get("resource_id"), str) or obj["resource_id"] not in resources:
            raise SpatialModelError(f"object {obj['id']} references missing resource")
        for entity_id in obj["ha"]["entity_ids"]:
            if entity_id in entity_owners:
                raise SpatialModelError(f"HA entity {entity_id} maps to multiple spatial objects")
            entity_owners[entity_id] = obj["id"]
    items = unique_rows("items") if "items" in model else {}
    source_rows = _editable_source(model, spaces, items) if model["model_id"] == EDITABLE_ID else {}
    for key, item in items.items():
        _require_keys(item, {"id", "name", "space_id", "position", "size", "yaw", "kind"}, key)
        if not NODE_ID.fullmatch(key) or key in spaces or key in objects:
            raise SpatialModelError(f"invalid or conflicting item id: {key}")
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            raise SpatialModelError(f"{key} needs a name")
        room = item.get("space_id")
        if not isinstance(room, str) or spaces.get(room, {}).get("type") != "room":
            raise SpatialModelError(f"{key} needs a room")
        if "position" in item:
            _vector(item["position"], f"{key}.position")
        if "size" in item:
            _vector(item["size"], f"{key}.size", positive=True)

        if not isinstance(item.get("kind", "item"), str) or not item.get("kind", "item").strip():
            raise SpatialModelError("invalid item kind")
        if source_rows:
            check_mercado_pose(item, spaces[room], source_rows[key])
        else:
            check_geometry(item, spaces[room])

    structure(model)
    placements = model.get("placements", [])
    if not isinstance(placements, list):
        raise SpatialModelError("placements must be an array")
    placed = set()
    for link in placements:
        _require_keys(
            link, {"device_id", "on_item_id", "offset_xz", "position", "size", "yaw"}, "placement"
        )
        device = link.get("device_id")
        support = link.get("on_item_id")
        if not isinstance(device, str) or not device.strip() or device in placed:
            raise SpatialModelError("each placed device needs one unique HA device_id")
        placed.add(device)
        check_geometry(link)
        if "on_item_id" not in link:
            if "offset_xz" in link or not ({"position", "size", "yaw"} & link.keys()):
                raise SpatialModelError("free device needs geometry without offset")
            continue
        if "position" in link:
            raise SpatialModelError("supported position is derived")
        if not isinstance(support, str) or support not in items:
            raise SpatialModelError("placement needs an existing support item")
        if not spaces[items[support]["space_id"]]["ha"].get("area_id"):
            raise SpatialModelError("support room needs an HA area")
        if "offset_xz" in link:
            offset = link["offset_xz"]
            if not isinstance(offset, list) or len(offset) != 2:
                raise SpatialModelError("offset_xz needs two numbers")
            _vector([*offset, 0], "offset_xz")
            if size := items[support].get("size"):
                if abs(offset[0]) > size[0] / 2 or abs(offset[1]) > size[2] / 2:
                    raise SpatialModelError("offset_xz is outside the support surface")
                if not stored and outside_oval(model, items[support], offset):
                    raise SpatialModelError("放置中心超出椭圆支撑面，请调整 X / Z 偏移")
        table = items[support]
        check_pose = check_mercado_pose if source_rows else check_geometry
        check_pose(
            {
                **link,
                "position": contact_position(table, link),
                "yaw": table.get("yaw", 0) + link.get("yaw", 0),
            },
            spaces[table["space_id"]],
        )
    return model


def contact_position(item: dict, link: dict) -> list[float] | None:
    """Device base in room axes. Unknown geometry stays unknown."""
    if "position" not in item or "size" not in item or "offset_xz" not in link:
        return None
    x, y, z = item["position"]
    dx, dz = link["offset_xz"]
    angle = item.get("yaw", 0)
    return [
        x + dx * cos(angle) + dz * sin(angle),
        y + item["size"][1],
        z - dx * sin(angle) + dz * cos(angle),
    ]


def check_geometry(node, room=None):
    """Bottom-center coordinates. Check the rotated footprint in the room frame."""
    angle = node.get("yaw", 0)
    _vector([angle, 0, 0], "yaw")
    if "size" in node:
        _vector(node["size"], "size", positive=True)
    if "position" in node and (node["position"] is not None or "on_item_id" not in node):
        _vector(node["position"], "position")
    if not room:
        return
    w, h, d = node.get("size", [0, 0, 0])
    a, b = abs(cos(angle)), abs(sin(angle))
    W, H, D = room["size"]
    x, y, z = node.get("position") or [0, 0, 0]
    if (
        2 * abs(x) + a * w + b * d > W + 1e-8
        or 2 * abs(z) + b * w + a * d > D + 1e-8
        or y < 0
        or y + h > H + 1e-8
    ):
        raise SpatialModelError("geometry outside room")


def structure(model):
    """Derive axis-aligned walls from room edges, then openings from walls."""
    rooms = {r["id"]: r for r in model["spaces"] if r["type"] == "room"}
    used = {r["id"] for k in ("spaces", "items", "objects") for r in model.get(k, [])}
    result = {}
    edges = set()
    for group in ("walls", "openings"):
        rows = model.get(group, [])
        if not isinstance(rows, list):
            raise SpatialModelError("structure must be an array")
        for row in rows:
            wall = group == "walls"
            fields = (
                {"room_ids", "side", "thickness"}
                if wall
                else {"wall_id", "type", "offset", "width", "height", "sill", "contact_entity_id"}
            )
            _require_keys(row, fields | {"id", "name"}, group)
            if "contact_entity_id" in row:
                source=row["contact_entity_id"]
                if not isinstance(source,str) or not re.fullmatch(r"binary_sensor\.[a-z0-9_]+",source):
                    raise SpatialModelError("opening requires a binary sensor")
            key = row.get("id")
            if not isinstance(key, str) or not NODE_ID.fullmatch(key) or key in used:
                raise SpatialModelError("duplicate or invalid structure id")
            used.add(key)
            if not isinstance(row.get("name"), str) or not row["name"].strip():
                raise SpatialModelError("structure needs name")
            if wall:
                ids = row.get("room_ids")
                side = row.get("side")
                if (
                    not isinstance(ids, list)
                    or len(ids) not in (1, 2)
                    or any(not isinstance(i, str) or i not in rooms for i in ids)
                    or len(set(ids)) != len(ids)
                    or side not in ("+x", "-x", "+z", "-z")
                ):
                    raise SpatialModelError("wall needs distinct rooms and a side")
                first = rooms[ids[0]]
                axis = 0 if side[1] == "x" else 2
                along = 2 - axis
                sign = 1 if side[0] == "+" else -1
                pos = first["transform"]["position"].copy()
                pos[axis] += sign * first["size"][axis] / 2
                width = first["size"][along]
                height = first["size"][1]
                thickness = row.get("thickness")
                _vector([width, height, thickness], "wall", positive=True)
                edge = (first["parent_id"], axis, tuple(pos), width)
                if edge in edges:
                    raise SpatialModelError("duplicate wall edge")
                edges.add(edge)
                for i in ids:
                    other = rooms[i]
                    t = other["transform"]
                    direction = sign if i == ids[0] else -sign
                    if (
                        other["parent_id"] != first["parent_id"]
                        or any(t["rotation"])
                        or abs(
                            t["position"][axis] + direction * other["size"][axis] / 2 - pos[axis]
                        )
                        > 1e-7
                        or abs(t["position"][along] - pos[along])
                        + abs(other["size"][along] - width)
                        > 1e-7
                        or t["position"][1] != pos[1]
                        or other["size"][1] != height
                    ):
                        raise SpatialModelError("wall must coincide with both room edges")
                result[key] = dict(
                    row,
                    type="wall",
                    frame=first["parent_id"],
                    position=pos,
                    size=[width, height, thickness],
                    yaw=-pi / 2 if axis == 0 else 0,
                    opening_ids=[],
                )
            else:
                parent = row.get("wall_id")
                base = result.get(parent) if isinstance(parent, str) else None
                if not base or base["type"] != "wall" or row.get("type") not in ("door", "window"):
                    raise SpatialModelError("opening needs wall")
                offset, width, height, sill = (
                    row.get(k) for k in ("offset", "width", "height", "sill")
                )
                _vector([offset, width, height], "opening")
                _vector([sill, 0, 0], "sill")
                w, h, d = base["size"]
                if (
                    width <= 0
                    or height <= 0
                    or sill < 0
                    or abs(offset) + width / 2 > w / 2
                    or sill + height > h
                    or (row["type"] == "door" and sill != 0)
                ):
                    raise SpatialModelError("opening outside wall")
                pos = base["position"].copy()
                pos[2 if base["yaw"] else 0] += offset
                pos[1] += sill
                base["opening_ids"].append(key)
                result[key] = dict(
                    row,
                    frame=base["frame"],
                    room_ids=base["room_ids"],
                    position=pos,
                    size=[width, height, d],
                    yaw=base["yaw"],
                )
    return result


def _require_keys(value: Any, allowed: set[str], label: str) -> None:
    if not isinstance(value, dict) or value.keys() - allowed:
        raise SpatialModelError(f"{label} has invalid or unknown fields")


def _validate_node(node: dict[str, Any], fields: set[str]) -> None:
    label = node["id"]
    _require_keys(node, fields, label)
    if fields - node.keys():
        raise SpatialModelError(f"{label} is missing required fields")
    if not NODE_ID.fullmatch(label) or not isinstance(node["name"], str) or not node["name"]:
        raise SpatialModelError(f"{label} needs a valid ID and a non-empty name")
    transform = node["transform"]
    _require_keys(transform, {"position", "rotation"}, f"{label}.transform")
    _vector(transform.get("position"), f"{label}.position")
    _vector(transform.get("rotation"), f"{label}.rotation")
    _vector(node["size"], f"{label}.size", positive=True)


def _validate_ha(node: dict[str, Any], *, is_device: bool) -> None:
    ha = node["ha"]
    label = node["id"]
    _require_keys(ha, {"area_id", "entity_ids", "device_identifiers"} if is_device else {"area_id"}, f"{label}.ha")
    if "area_id" in ha and (not isinstance(ha["area_id"], str) or not ha["area_id"]):
        raise SpatialModelError(f"{label} ha.area_id must be a non-empty string")
    if not is_device:
        return
    entities = ha.get("entity_ids")
    if not isinstance(entities, list) or not entities or not all(
        isinstance(entity, str) and ENTITY_ID.fullmatch(entity) for entity in entities
    ):
        raise SpatialModelError(f"{label} has invalid HA entity_ids")
    identifiers = ha.get("device_identifiers", [])
    if not isinstance(identifiers, list) or any(
        not isinstance(item, list) or len(item) != 2
        or not all(isinstance(part, str) and part for part in item)
        for item in identifiers
    ) or len({tuple(item) for item in identifiers}) != len(identifiers):
        raise SpatialModelError(f"{label} has invalid device_identifiers")


def load_fixture() -> dict[str, Any]:
    """Read and validate the bundled development fixture."""
    return validate_model(json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))


def build_response(
    model: dict[str, Any],
    *,
    states: dict[str, Any] | None = None,
    devices: dict[str, Any] | None = None,
    areas: dict[str, Any] | None = None,
    source: str = "ha_store",
) -> dict[str, Any]:
    """Keep durable twin definitions separate from HA's volatile state."""
    validate_model(model, stored=True)
    entity_ids = {
        entity_id
        for obj in model["objects"]
        for entity_id in obj["ha"]["entity_ids"]
    }
    state_snapshot = {}
    for entity_id in sorted(entity_ids):
        state = (states or {}).get(entity_id)
        if state is None:
            continue
        state_snapshot[entity_id] = {
            "state": state.state,
            "attributes": copy.deepcopy(dict(state.attributes)),
            "last_changed": state.last_changed.isoformat() if state.last_changed else None,
        }
    extra = {}
    if can_create(model):
        extra["editable_seed"] = editable_seed()
    elif model["model_id"] == EDITABLE_ID:
        extra["original_model"] = copy.deepcopy(_original())
    return {
        **extra,
        "response_version": MODEL_RESPONSE_VERSION,
        "source": source,
        "model": copy.deepcopy(model),
        "ha_snapshot": {
            "areas": copy.deepcopy(areas or {}),
            "devices": copy.deepcopy(devices or {}),
            "entities": state_snapshot,
        },
    }


def validate_response(response: Any) -> dict[str, Any]:
    if not isinstance(response, dict) or response.get("response_version") != MODEL_RESPONSE_VERSION:
        raise SpatialModelError("invalid spatial model response envelope")
    validate_model(response.get("model"), stored=True)
    if not isinstance(response.get("ha_snapshot"), dict):
        raise SpatialModelError("response must include a separate ha_snapshot")
    return response


class SpatialModelStore:
    """HA Store adapter for the durable model; volatile HA states are never saved here."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self._model: dict[str, Any] | None = None
        self._lock = Lock()

    async def _load(self) -> dict[str, Any]:
        stored = await self._store.async_load()
        self._model = validate_model(stored, stored=True) if stored is not None else empty_model()
        return self._model

    async def async_get(self) -> dict[str, Any]:
        async with self._lock:
            if self._model is None:
                await self._load()
            return copy.deepcopy(self._model)

    async def async_save(self, model: Any, expected: dict | None = None) -> dict[str, Any]:
        normalized = copy.deepcopy(validate_model(model))
        async with self._lock:
            if self._model is None:
                await self._load()
            if expected is not None and not _same(self._model, expected):
                raise SpatialModelError("模型已更新，请刷新后重试")
            current = self._model["model_id"]
            target = normalized["model_id"]
            if target == ORIGINAL_ID and not _same(normalized, _original()):
                raise SpatialModelError("Mercado original is read-only")
            if EDITABLE_ID in (current, target):
                if expected is None or target != EDITABLE_ID:
                    raise SpatialModelError("Mercado edits require expected and the same editable model")
                if current != EDITABLE_ID and not (
                    can_create(self._model) and _same(normalized, editable_seed())
                ):
                    raise SpatialModelError("create Mercado explicitly from the original or empty model")
            await self._store.async_save(normalized)
            # Some HA Store versions log I/O failures without raising.
            if await self._store.async_load() != normalized:
                raise SpatialModelWriteError("The saved model could not be verified")
            self._model = normalized
            return copy.deepcopy(normalized)


async def websocket_get_spatial_model(hass: Any, connection: Any, msg: dict[str, Any]) -> None:
    """Read model definitions and a separate snapshot of current HA registries/states."""
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import device_registry as dr

    from .house import matching_devices, project_house

    store: SpatialModelStore | None = hass.data.get(SPATIAL_STORE_KEY)
    if store is None:
        connection.send_error(msg["id"], "not_ready", "Spatial model storage is not initialized")
        return
    try:
        model = await store.async_get()
    except SpatialModelError as error:
        connection.send_error(msg["id"], "invalid_model", str(error))
        return
    area_ids = {space["ha"].get("area_id") for space in model["spaces"]}
    areas = {
        area.id: {"name": area.name}
        for area in ar.async_get(hass).async_list_areas()
        if area.id in area_ids
    }
    registry = dr.async_get(hass)
    devices = {}
    for obj in model["objects"]:
        for identifier in obj["ha"].get("device_identifiers", []):
            key = f"{identifier[0]}:{identifier[1]}"
            matches = matching_devices(registry, identifier)
            if len(matches) == 1:
                device = matches[0]
                devices[key] = {"id": device.id, "area_id": device.area_id}
    response = build_response(
        model,
        states={
            entity_id: hass.states.get(entity_id)
            for obj in model["objects"]
            for entity_id in obj["ha"]["entity_ids"]
        },
        areas=areas,
        devices=devices,
    )
    response["ha_snapshot"]["house"] = project_house(hass, model)
    connection.send_result(msg["id"], validate_response(response))


async def websocket_set_spatial_model(hass: Any, connection: Any, msg: dict[str, Any]) -> None:
    """Replace a complete validated twin definition; HA states remain read-only projections."""
    store: SpatialModelStore | None = hass.data.get(SPATIAL_STORE_KEY)
    if store is None:
        connection.send_error(msg["id"], "not_ready", "Spatial model storage is not initialized")
        return
    try:
        from .house import validate_placements

        model = validate_model(msg.get("model"))
        validate_placements(hass, model)
        model = await store.async_save(model, msg.get("expected"))
    except (SpatialModelError, TypeError, KeyError) as error:
        connection.send_error(msg["id"], "invalid_model", str(error))
        return
    except (SpatialModelWriteError, OSError):
        connection.send_error(msg["id"], "write_failed", "The model could not be saved to HA storage")
        return
    # Invalidate only after durable readback. No model or identifiers on the bus.
    hass.bus.async_fire("quanyu_zhilian_spatial_model_updated")
    connection.send_result(msg["id"], {
        "schema_version": model["schema_version"],
        "model_id": model["model_id"],
        "space_count": len(model["spaces"]),
        "object_count": len(model["objects"]),
        "item_count": len(model.get("items", [])),
        "placement_count": len(model.get("placements", [])),
    })
