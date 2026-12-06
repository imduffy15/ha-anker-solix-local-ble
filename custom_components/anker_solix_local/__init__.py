"""X1 telemetry and verified configuration over Home Assistant Bluetooth."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN as DOMAIN, PLATFORMS
from .coordinator import X1Coordinator
from .services import async_register_services

type X1ConfigEntry = ConfigEntry[X1Coordinator]


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register domain-level services once when the integration loads."""
    async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: X1ConfigEntry) -> bool:
    """Set up Anker SOLIX Local BLE from a config entry."""
    async_register_services(hass)
    coordinator = X1Coordinator(hass, entry)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.start()
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: X1ConfigEntry) -> None:
    """Reload config entry when options or data are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: X1ConfigEntry) -> bool:
    """Unload a config entry and cleanly close the BLE session."""
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.stop()
        return True
    return False
