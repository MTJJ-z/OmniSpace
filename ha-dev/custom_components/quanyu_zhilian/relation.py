"""Resolve exactly one available light on a saved support for HA automations."""

import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN
from .house import belongs, project_house
from .spatial_model import SPATIAL_STORE_KEY


def register_relation(hass):
    async def resolve(call):
        model = await hass.data[SPATIAL_STORE_KEY].async_get()
        house = project_house(hass, model)
        room_id = call.data["room_id"]
        item_id = call.data["item_id"]
        room = house["rooms"].get(room_id)
        item = house["nodes"].get(item_id)
        if not room or not room["area_id"]:
            return {"reason": "unbound_room"}
        if room["area_id"] != call.data["area_id"]:
            return {"reason": "wrong_area"}
        if not item or item["type"] != "item" or item["frame"] != room_id:
            return {"reason": "wrong_support"}
        source = room["temperature_entity_id"]
        obs = house["observations"].get(source)
        if not obs or not obs["available"]:
            return {"reason": "missing_temperature"}
        if source != call.data["source"] or obs["context_id"] != call.data["observation_context"]:
            return {"reason": "stale_observation"}
        targets = [
            entity
            for key in house["nodes"][room_id]["members"]
            if (node := house["nodes"][key]).get("on_item_id") == item_id
            and node.get("placement_valid")
            for entity in node["ha"]["entity_ids"]
            if entity.startswith("light.") and belongs(hass, entity, room["area_id"])
        ]
        if len(targets) != 1:
            return {"reason": "ambiguous" if targets else "no_light", "count": len(targets)}
        state = hass.states.get(targets[0])
        if not state or state.state not in ("on", "off") or state.attributes.get("restored"):
            return {"reason": "unavailable"}
        return {"reason": "unique", "entity_id": targets[0]}

    async_register_admin_service(
        hass,
        DOMAIN,
        "resolve_support_light",
        resolve,
        vol.Schema(
            {
                vol.Required(k): str
                for k in ("room_id", "item_id", "area_id", "source", "observation_context")
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
