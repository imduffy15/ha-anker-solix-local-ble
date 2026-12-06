"""Response-only Wi-Fi scan action. Credentials use the options form."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
import voluptuous as vol

from .ble.client import SolixClient
from .const import DOMAIN

SERVICE_SCAN_WIFI = "scan_wifi"

_SCAN_WIFI_SCHEMA = vol.Schema({vol.Optional("entry_id"): str})


def _resolve_entry(hass: HomeAssistant, entry_id: str | None) -> Any:
    if entry_id:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or not getattr(entry, "runtime_data", None):
            raise ServiceValidationError("Select a loaded Anker SOLIX Local BLE integration")
        return entry
    loaded = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if getattr(entry, "runtime_data", None) and entry.runtime_data.running
    ]
    if len(loaded) == 1:
        return loaded[0]
    if not loaded:
        raise ServiceValidationError("No loaded Anker SOLIX Local BLE integration found")
    raise ServiceValidationError(
        "Multiple Anker SOLIX Local BLE integrations are configured; specify entry_id"
    )


def async_register_services(hass: HomeAssistant) -> None:
    """Register integration services once."""
    if hass.services.has_service(DOMAIN, SERVICE_SCAN_WIFI):
        return

    async def scan(call: ServiceCall) -> dict[str, Any]:
        entry = _resolve_entry(hass, call.data.get("entry_id"))
        coordinator = entry.runtime_data

        async def operation(client: SolixClient) -> list[dict[str, Any]]:
            return [asdict(network) for network in await client.scan_wifi()]

        return {"networks": await coordinator.async_control(operation, timeout=60)}

    hass.services.async_register(
        DOMAIN,
        SERVICE_SCAN_WIFI,
        scan,
        schema=_SCAN_WIFI_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
