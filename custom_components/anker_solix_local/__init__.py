"""X1 telemetry and verified configuration over Home Assistant Bluetooth."""
from homeassistant.const import Platform
from .coordinator import X1Coordinator
from .services import async_register_services

DOMAIN = "anker_solix_local"
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SELECT, Platform.NUMBER, Platform.SWITCH, Platform.TEXT]

async def async_setup_entry(hass, entry):
    coordinator = X1Coordinator(hass, entry)
    entry.runtime_data = coordinator
    async_register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.start()
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True

async def _reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)

async def async_unload_entry(hass, entry):
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.stop()
        if not any(other.entry_id != entry.entry_id and getattr(other, "runtime_data", None)
                   and other.runtime_data.running for other in hass.config_entries.async_entries(DOMAIN)):
            hass.services.async_remove(DOMAIN, "scan_wifi")
        return True
    return False
