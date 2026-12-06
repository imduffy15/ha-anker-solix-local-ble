"""Response-only Wi-Fi scan action. Credentials use the options form."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
import voluptuous as vol

from .const import DOMAIN

if TYPE_CHECKING:
    from . import X1ConfigEntry

SERVICE_SCAN_WIFI = "scan_wifi"

_SCAN_WIFI_SCHEMA = vol.Schema({vol.Optional("entry_id"): str})


def _is_ready(entry: Any) -> bool:
    return (
        entry is not None
        and entry.domain == DOMAIN
        and entry.state is ConfigEntryState.LOADED
        and getattr(entry, "runtime_data", None) is not None
        and entry.runtime_data.running
    )


def _resolve_entry(hass: HomeAssistant, entry_id: str | None) -> X1ConfigEntry:
    if entry_id:
        entry = hass.config_entries.async_get_entry(entry_id)
        if not _is_ready(entry):
            raise ServiceValidationError("Select a loaded Anker SOLIX Local BLE integration")
        return entry  # type: ignore[return-value]
    loaded = [entry for entry in hass.config_entries.async_entries(DOMAIN) if _is_ready(entry)]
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
        return {"networks": await entry.runtime_data.async_scan_wifi()}

    hass.services.async_register(
        DOMAIN,
        SERVICE_SCAN_WIFI,
        scan,
        schema=_SCAN_WIFI_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
