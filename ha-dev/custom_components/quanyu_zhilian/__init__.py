"""Quanyu Zhilian managed CYD gateways."""

import voluptuous as vol
from homeassistant.components import mqtt, websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store

from .const import CONF_AREA_ID, CONF_GATEWAY_ID, DOMAIN
from .coordinator import GatewayCoordinator
from .house import subscribe_rooms, websocket_query
from .ir_services import register_ir_services
from .panel import async_setup_panel
from .relation import register_relation
from .spatial_model import (
    SPATIAL_STORE_KEY,
    SpatialModelStore,
    _original,
    websocket_get_spatial_model,
    websocket_set_spatial_model,
)

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)

PLATFORMS = (
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.BUTTON,
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register shared HA views and the persistent spatial model endpoint."""
    await async_setup_panel(hass)
    await hass.async_add_executor_job(_original)
    spatial_model = SpatialModelStore(Store(hass, 1, SPATIAL_STORE_KEY, private=True, atomic_writes=True))
    hass.data[SPATIAL_STORE_KEY] = spatial_model
    subscribe_rooms(hass)
    register_relation(hass)
    websocket_api.async_register_command(
        hass,
        websocket_api.websocket_command({
            "type": f"{DOMAIN}/spatial_model/query",
            vol.Required("room_id"): str,
            vol.Optional("via"): vol.In(("adjacent","connected")),
            vol.Optional("hops"): vol.All(int,vol.Range(min=0)),
            vol.Optional("kind"): str,
        })(websocket_api.require_admin(websocket_api.async_response(websocket_query))),
    )
    websocket_api.async_register_command(
        hass,
        websocket_api.websocket_command({"type": f"{DOMAIN}/spatial_model/get"})(
            websocket_api.require_admin(websocket_api.async_response(websocket_get_spatial_model))
        ),
    )
    websocket_api.async_register_command(
        hass,
        websocket_api.websocket_command({"type": f"{DOMAIN}/spatial_model/set", vol.Required("model"): dict, vol.Optional("expected"): dict})(
            websocket_api.require_admin(websocket_api.async_response(websocket_set_spatial_model))
        ),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a gateway; offline devices can load and reconnect later."""
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady("Configure and enable the MQTT integration first")
    coordinator = GatewayCoordinator(hass, dict(entry.data), entry)
    entry.runtime_data = coordinator
    coordinators = hass.data.setdefault(DOMAIN, {})
    coordinators[entry.data[CONF_GATEWAY_ID]] = coordinator
    register_ir_services(hass)
    if not hass.services.has_service(DOMAIN, "execute"):
        async def get_gateway(call):
            gateway = hass.data.get(DOMAIN, {}).get(call.data.get("gateway_id"))
            if gateway is None:
                raise HomeAssistantError("Unknown CYD gateway_id")
            return gateway

        async def execute(call):
            gateway = await get_gateway(call)
            await gateway.async_command(
                call.data["command_id"],
                target=call.data["component_id"],
                command_id=call.data["command_id"],
                parameters=call.data.get("parameters", {}),
            )

        hass.services.async_register(
            DOMAIN,
            "execute",
            execute,
            schema=vol.Schema(
                {
                    vol.Required("gateway_id"): cv.string,
                    vol.Required("component_id"): cv.string,
                    vol.Required("command_id"): cv.string,
                    vol.Optional("parameters", default={}): dict,
                }
            ),
        )
    registry = dr.async_get(hass)
    identifier = (DOMAIN, entry.data[CONF_GATEWAY_ID])
    existing = (
        registry.async_get_device_by_identifier(identifier, entry.entry_id)
        if hasattr(registry, "async_get_device_by_identifier")
        else registry.async_get_device(identifiers={identifier})
    )
    device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.data[CONF_GATEWAY_ID])},
        manufacturer="全域智联",
        model="CYD ESP32-32E-1",
        name=f"CYD {entry.data[CONF_GATEWAY_ID]}",
        configuration_url=f"homeassistant://quanyu-zhilian?gateway={entry.data[CONF_GATEWAY_ID]}",
    )
    coordinator.device_id = device.id
    # Only initialize the area on creation. Subsequent device-area edits in HA
    # are authoritative and must not be overwritten by a reload.
    if existing is None and (area_id := entry.data.get(CONF_AREA_ID)):
        if ar.async_get(hass).async_get_area(area_id):
            registry.async_update_device(device.id, area_id=area_id)
    try:
        await coordinator.async_start()
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        coordinator.async_stop()
        raise
    entry.async_on_unload(coordinator.async_stop)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload entities, MQTT subscriptions, timer and pending commands."""
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        entry.runtime_data.async_stop()
        hass.data.get(DOMAIN, {}).pop(entry.data[CONF_GATEWAY_ID], None)
        return True
    return False
