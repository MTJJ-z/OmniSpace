"""Serve the bundled offline panel using HA's authenticated frontend connection."""

from pathlib import Path

from homeassistant.components import panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant


async def async_setup_panel(hass: HomeAssistant) -> None:
    frontend = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths([
        StaticPathConfig("/quanyu_zhilian/panel.js", str(frontend / "panel.js"), False),
        StaticPathConfig("/quanyu_zhilian/spatial", str(frontend / "spatial"), False),
    ])
    await panel_custom.async_register_panel(
        hass, frontend_url_path="quanyu-zhilian", webcomponent_name="quanyu-zhilian-panel",
        sidebar_title="全域智联", sidebar_icon="mdi:remote", require_admin=True,
        module_url="/quanyu_zhilian/panel.js?v=0.3.3", config_panel_domain="quanyu_zhilian",
    )
    await panel_custom.async_register_panel(
        hass, frontend_url_path="quanyu-space-twin", webcomponent_name="quanyu-space-twin-panel",
        sidebar_title="空间孪生", sidebar_icon="mdi:floor-plan", require_admin=True,
        module_url="/quanyu_zhilian/spatial/space-twin-view.js", config_panel_domain="quanyu_zhilian",
    )
    await panel_custom.async_register_panel(
        hass, frontend_url_path="quanyu-devices", webcomponent_name="quanyu-devices",
        sidebar_title="设备与空间", sidebar_icon="mdi:devices", require_admin=True,
        module_url="/quanyu_zhilian/spatial/devices.js", config_panel_domain="quanyu_zhilian",
    )
