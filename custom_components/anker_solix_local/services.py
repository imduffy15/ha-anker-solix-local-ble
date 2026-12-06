"""Response-only Wi-Fi scan action. Credentials use the options form."""
from dataclasses import asdict
import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError

DOMAIN = "anker_solix_local"

def async_register_services(hass):
    async def scan(call):
        entry = hass.config_entries.async_get_entry(call.data["entry_id"])
        if entry is None or entry.domain != DOMAIN or not getattr(entry, "runtime_data", None):
            raise HomeAssistantError("Select a loaded Anker SOLIX Local BLE integration")
        coordinator = entry.runtime_data
        async def operation(client):
            return [asdict(network) for network in await client.scan_wifi()]
        return {"networks": await coordinator.async_control(operation, timeout=60)}

    hass.services.async_register(DOMAIN, "scan_wifi", scan,
        schema=vol.Schema({vol.Required("entry_id"): str}),
        supports_response=SupportsResponse.ONLY)
