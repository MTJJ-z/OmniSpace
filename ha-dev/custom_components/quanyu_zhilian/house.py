"""Join v1 geometry to HA registries. No device inventory or state cache."""

from math import isfinite

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import DOMAIN
from .reference import reference_nodes
from .spatial_model import (
    EDITABLE_ID,
    SpatialModelError,
    check_geometry,
    check_mercado_pose,
    contact_position,
    outside_oval,
    structure,
    surface_shape,
    validate_bound_areas,
)

ROOM_EVENT = f"{DOMAIN}_room_temperature"


def matching_devices(registry, identifier):
    """v1 identifiers need not be unique across HA config entries."""
    keys = {tuple(identifier)}
    if hasattr(registry, "async_get_devices"):
        return registry.async_get_devices(identifiers=keys)
    device = registry.async_get_device(identifiers=keys)
    return [device] if device else []


def observation(source: str | None, state: State | None, kind="temperature") -> dict:
    """Project one HA state. Never substitute a prior value or guess a unit."""
    value = unit = None
    if state is not None:
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if (
            state.attributes.get(ATTR_DEVICE_CLASS) == kind
            and (unit == "%" if kind == "humidity" else unit in ("°C", "°F", "K"))
            and not state.attributes.get("restored")
        ):
            try:
                number = float(state.state)
                if isfinite(number) and (kind != "humidity" or 0 <= number <= 100):
                    value = number
            except ValueError:
                pass
    return {
        "entity_id": source,
        "value": value,
        "unit": unit,
        "available": value is not None,
        "last_updated": state.last_updated.isoformat() if state else None,
        "last_reported": state.last_reported.isoformat() if state else None,
        "context_id": state.context.id if state else None,
    }


def belongs(hass, source, area_id):
    entry = er.async_get(hass).async_get(source)
    if not entry or entry.disabled:
        return False
    if entry.area_id or not entry.device_id:
        return entry.area_id == area_id
    device = dr.async_get(hass).async_get(entry.device_id)
    return device is not None and effective(hass, device) == area_id


def effective(hass, device):
    if hasattr(dr, "async_get_effective_area_id"):
        return dr.async_get_effective_area_id(hass, device)
    return device.area_id


def _placements(hass, model):
    devices = dr.async_get(hass)
    rooms = {s["id"]: s["ha"].get("area_id") for s in model["spaces"]}
    items = {s["id"]: s for s in model.get("items", [])}
    for link in model.get("placements", []):
        item = items.get(link.get("on_item_id"))
        device = devices.async_get(link["device_id"])
        area = effective(hass, device) if device else None
        room = next(
            (r for r in model["spaces"] if r["type"] == "room" and area and rooms[r["id"]] == area),
            None,
        )
        valid = bool(
            device
            and device.id == link["device_id"]
            and room
            and ar.async_get(hass).async_get_area(area)
            and (not item or item["space_id"] == room["id"])
        )
        if valid and item and outside_oval(model, item, link.get("offset_xz")):
            valid = False
        if valid and not item:
            try:
                if model["model_id"] == EDITABLE_ID:
                    check_mercado_pose(link, room)
                else:
                    check_geometry(link, room)
            except SpatialModelError:
                valid = False
        yield link, item, valid


def contact_valid(hass, node, rooms):
    key = node["contact_entity_id"]
    entry = er.async_get(hass).async_get(key)
    return (
        entry is not None
        and (entry.device_class or entry.original_device_class) in (node["type"], "opening")
        and any(belongs(hass, key, rooms[r]) for r in node["room_ids"])
    )


def validate_placements(hass: HomeAssistant, model: dict) -> None:
    """Reject dangling/cross-area writes and conflicting legacy device anchors."""
    if model["model_id"] == EDITABLE_ID:
        validate_bound_areas(model, ar.async_get(hass).async_get_area)
    if model.get("walls"):
        areas = [r["ha"].get("area_id") for r in model["spaces"] if r["type"] == "room"]
        if len(set(areas)) != len(areas) or any(
            not a or not ar.async_get(hass).async_get_area(a) for a in areas
        ):
            raise SpatialModelError("structure requires distinct existing HA areas")
        room_map = {r["id"]: r["ha"].get("area_id") for r in model["spaces"]}
        contacts = set()
        for n in structure(model).values():
            if key := n.get("contact_entity_id"):
                if key in contacts or not contact_valid(hass, n, room_map):
                    raise SpatialModelError("invalid, duplicate or misplaced contact")
                contacts.add(key)
    if not model.get("placements"):
        return
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    anchored = set()
    for obj in model["objects"]:
        for key in obj["ha"].get("device_identifiers", []):
            anchored.update(device.id for device in matching_devices(devices, key))
        for key in obj["ha"]["entity_ids"]:
            if entry := entities.async_get(key):
                anchored.add(entry.device_id)
    for link, _, valid in _placements(hass, model):
        if not valid or link["device_id"] in anchored:
            raise SpatialModelError("placement needs an unanchored HA device in the support area")


def project_house(hass: HomeAssistant, model: dict) -> dict:
    """Return room membership, device identities and shared observation references."""
    areas, devices, entities = ar.async_get(hass), dr.async_get(hass), er.async_get(hass)
    rooms, inventory, readings = {}, {}, {}

    def read(source, kind="temperature"):
        if source and source not in readings:
            readings[source] = observation(source, hass.states.get(source), kind)

    for space in model["spaces"]:
        if space["type"] != "room":
            continue
        area_id = space["ha"].get("area_id")
        area = areas.async_get_area(area_id) if area_id else None
        source = getattr(area, "temperature_entity_id", None)
        selected = source
        if source and not belongs(hass, source, area_id):
            source = None
        read(source)
        humidity = getattr(area, "humidity_entity_id", None)
        if humidity and not belongs(hass, humidity, area_id):
            humidity = None
        read(humidity, "humidity")
        room = rooms[space["id"]] = {
            "humidity_entity_id": humidity,
            "area_id": area_id,
            "name": area.name if area else space["name"],
            "floor_id": getattr(area, "floor_id", None),
            "temperature_entity_id": source,
            "selected_temperature_entity_id": selected,
            "device_ids": [],
            "entity_ids": [],
            "item_ids": [],
        }
        if not area:
            continue
        members = {
            e.entity_id for e in er.async_entries_for_area(entities, area_id) if not e.disabled
        }
        for device in dr.async_entries_for_area(devices, area_id):
            room["device_ids"].append(device.id)
            entries = er.async_entries_for_device(entities, device.id)
            members.update(e.entity_id for e in entries if not e.area_id)
            inventory[device.id] = {
                "name": device.name_by_user or device.name,
                "area_id": area_id,
                "via_device_id": getattr(device, "via_device_id", None),
                "entity_ids": sorted(e.entity_id for e in entries),
            }
        room["device_ids"].sort()
        room["entity_ids"] = sorted(members)
    for item in model.get("items", []):
        rooms[item["space_id"]]["item_ids"].append(item["id"])
    for device in inventory.values():
        refs = []
        humidity_refs = []
        for key in device["entity_ids"]:
            state = hass.states.get(key)
            entry = entities.async_get(key)
            if key.startswith("sensor.") and (
                (state and state.attributes.get(ATTR_DEVICE_CLASS) == "humidity")
                or entry.original_device_class == "humidity"
            ):
                read(key, "humidity")
                humidity_refs.append(key)
                continue
            if key in readings or (
                key.startswith("sensor.")
                and (
                    (state and state.attributes.get(ATTR_DEVICE_CLASS) == "temperature")
                    or entry.original_device_class == "temperature"
                )
            ):
                read(key)
                refs.append(key)
        device["temperature_entity_ids"] = refs
        device["humidity_entity_ids"] = humidity_refs
    positions = {
        link["device_id"]: {
            "valid": valid,
            "room_position": (contact_position(item, link) if item else link.get("position"))
            if valid
            else None,
        }
        for link, item, valid in _placements(hass, model)
    }
    nodes = physical(model, rooms, inventory, positions)
    room_map = {k: v["area_id"] for k, v in rooms.items()}
    for node in nodes.values():
        if source := node.get("contact_entity_id"):
            if not contact_valid(hass, node, room_map):
                node["contact_entity_id"] = None
                continue
            state = hass.states.get(source)
            obs = observation(source, state)
            valid = bool(
                state
                and not state.attributes.get("restored")
                and state.attributes.get(ATTR_DEVICE_CLASS) in (node["type"], "opening")
                and state.state in ("on", "off")
            )
            obs.update(value=state.state == "on" if valid else None, available=valid, unit=None)
            readings[source] = obs
    return {
        "nodes": nodes,
        "rooms": rooms,
        "devices": inventory,
        "observations": readings,
        "placements": positions,
    }


def physical(model, rooms, inventory, positions):
    """Single read index. HA devices live in a reserved namespace."""
    nodes = structure(model)
    items = {i["id"]: i for i in model.get("items", [])}
    links = {i["device_id"]: i for i in model.get("placements", [])}
    for r in model["spaces"]:
        key = r["id"]
        if key not in rooms:
            continue
        room = rooms[key]
        members = [
            i
            for i, n in nodes.items()
            if key in n.get("room_ids", []) and n["type"] in ("wall", "door", "window")
        ]

        def peers(kind, members=members, key=key):
            return sorted(
                {
                    j
                    for i in members
                    if nodes[i]["type"] == kind
                    for j in nodes[i]["room_ids"]
                    if j != key
                }
            )

        nodes[key] = dict(
            id=key,
            type="room",
            name=room["name"],
            frame=r["parent_id"],
            size=r["size"],
            position=r["transform"]["position"],
            rotation=r["transform"]["rotation"],
            yaw=r["transform"]["rotation"][1],
            ha=r["ha"],
            adjacent=peers("wall"),
            connected=peers("door"),
            members=members + room["item_ids"] + ["ha/" + d for d in room["device_ids"]],
            temperature_entity_id=room["temperature_entity_id"],
            humidity_entity_id=room["humidity_entity_id"],
        )
        for d in room["device_ids"]:
            device = inventory[d]
            link = links.get(d, {})
            pose = positions.get(d, {})
            support = link.get("on_item_id") if pose.get("valid") else None
            yaw = link.get("yaw") if pose.get("valid") else None
            if support and yaw is not None:
                yaw += items[support].get("yaw", 0)
            nodes["ha/" + d] = dict(
                id="ha/" + d,
                type="ha_device",
                name=device["name"],
                room_ids=[key],
                frame=key,
                position=pose.get("room_position"),
                size=link.get("size"),
                yaw=yaw,
                on_item_id=support,
                placement_valid=pose.get("valid"),
                ha=dict(device_id=d, entity_ids=device["entity_ids"], area_id=room["area_id"]),
                temperature_entity_ids=device["temperature_entity_ids"],
                humidity_entity_ids=device["humidity_entity_ids"],
            )
    for key, i in items.items():
        nodes[key] = dict(
            id=key,
            type="item",
            kind=i.get("kind"),
            name=i["name"],
            room_ids=[i["space_id"]],
            frame=i["space_id"],
            position=i.get("position"),
            size=i.get("size"),
            yaw=i.get("yaw"),
        )
    plan = model["metadata"].get("plan_geometry")
    if (
        isinstance(plan, dict)
        and plan.get("revision") == "mercado-type-a-p1-r4"
        and not model.get("walls")
    ):
        try:
            refs = reference_nodes(plan, rooms)
            if model["model_id"] == EDITABLE_ID:
                for key in items:
                    nodes[key]["basis"] = refs.pop(key)["basis"]
                    nodes[key]["surface_shape"] = surface_shape(model, items[key])
            if nodes.keys() & refs.keys():
                raise ValueError("reference collides with editable identity")
        except (ValueError, TypeError, KeyError, OverflowError, IndexError):
            # Opaque v1 metadata must not prevent the original model from loading.
            for r in rooms:
                nodes[r]["reference_error"] = "invalid_or_conflicting_geometry"
        else:
            nodes.update(refs)
            for key, n in refs.items():
                for r in n["room_ids"]:
                    nodes[r]["members"].append(key)
                    peers = set(n["room_ids"]) - {r}
                    if n["type"] == "door":
                        nodes[r]["connected"] = sorted(set(nodes[r]["connected"]) | peers)
                    if n["type"] == "door" or (
                        n["type"] == "wall" and n["kind"] == "partition" and len(n["room_ids"]) == 2
                    ):
                        nodes[r]["adjacent"] = sorted(set(nodes[r]["adjacent"]) | peers)
    for n in nodes.values():
        n.setdefault("ha", None)
    return nodes


@callback
def subscribe_rooms(hass: HomeAssistant) -> None:
    """Track only HA-selected sources once per integration, outside gateway reloads."""
    areas = ar.async_get(hass)
    unsubscribe = None

    @callback
    def changed(event):
        source = event.data["entity_id"]
        for area in areas.async_list_areas():
            if getattr(area, "humidity_entity_id", None) == source and belongs(
                hass, source, area.id
            ):
                old = observation(source, event.data["old_state"], "humidity")
                new = observation(source, event.data["new_state"], "humidity")
                if old["available"] and new["available"] and old["value"] != new["value"]:
                    hass.bus.async_fire(
                        f"{DOMAIN}_room_humidity",
                        {"area_id": area.id, "observation": new, "previous_percent": old["value"]},
                        context=event.context,
                    )
        before = observation(source, event.data["old_state"])
        after = observation(source, event.data["new_state"])
        if not before["available"] or not after["available"]:
            return
        previous = TemperatureConverter.convert(before["value"], before["unit"], "°C")
        current = TemperatureConverter.convert(after["value"], after["unit"], "°C")
        if previous == current:
            return
        for area in areas.async_list_areas():
            if area.temperature_entity_id == source and belongs(hass, source, area.id):
                hass.bus.async_fire(
                    ROOM_EVENT,
                    {
                        "area_id": area.id,
                        "observation": after,
                        "previous_c": previous,
                        "current_c": current,
                    },
                    context=event.context,
                )

    @callback
    def refresh(event=None):
        nonlocal unsubscribe
        if unsubscribe:
            unsubscribe()
            unsubscribe = None
        sources = {
            source
            for a in areas.async_list_areas()
            for source in (
                getattr(a, "temperature_entity_id", None),
                getattr(a, "humidity_entity_id", None),
            )
            if source
        }
        if sources:
            unsubscribe = async_track_state_change_event(hass, sources, changed)

    hass.bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, refresh)
    refresh()


async def websocket_query(hass, connection, msg):
    """Read one consistent projection. Structural paths do not imply passability."""
    from .spatial_model import SPATIAL_STORE_KEY

    model = await hass.data[SPATIAL_STORE_KEY].async_get()
    data = project_house(hass, model)
    nodes = data["nodes"]
    start = msg["room_id"]
    if start not in data["rooms"]:
        connection.send_error(msg["id"], "unknown_room", "Unknown start room")
        return
    paths = {start: [start]}
    frontier = [start]
    for _ in range(min(msg.get("hops", 0), len(data["rooms"]))):
        following = []
        for r in frontier:
            for peer in nodes[r][msg.get("via", "connected")]:
                if peer not in paths:
                    paths[peer] = [*paths[r], peer]
                    following.append(peer)
        frontier = following
        if not frontier:
            break
    hits = {}
    sources = set()
    for r in paths:
        for key in (r, *nodes[r]["members"]):
            n = nodes[key]
            if "kind" in msg and msg["kind"] not in (n["type"], n.get("kind")):
                continue
            hits[key] = n
            for field in ("humidity_entity_id", "temperature_entity_id", "contact_entity_id"):
                if source := n.get(field):
                    sources.add(source)
            for field in ("temperature_entity_ids", "humidity_entity_ids"):
                sources.update(n.get(field, []))
    connection.send_result(
        msg["id"],
        {
            "paths": paths,
            "nodes": hits,
            "observations": {k: v for k, v in data["observations"].items() if k in sources},
        },
    )
