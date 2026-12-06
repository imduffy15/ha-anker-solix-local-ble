"""X1 telemetry and verified configuration over Home Assistant Bluetooth."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN as DOMAIN, PLATFORMS
from .coordinator import X1Coordinator
from .services import async_register_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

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
    return True


async def async_unload_entry(hass: HomeAssistant, entry: X1ConfigEntry) -> bool:
    """Unload a config entry and cleanly close the BLE session."""
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.stop()
        return True
    return False
