"""Home Assistant Download Diagnostics support with automatic redaction."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
import time
from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data

from .ble.properties import ModbusMode, OperatingMode
from .const import CONF_ADDRESS, CONF_PROXY_SOURCE, CONF_USER_ID
from .grid_profiles import country_name, profile_info

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_TO_REDACT = frozenset(
    {
        CONF_ADDRESS,
        CONF_PROXY_SOURCE,
        CONF_USER_ID,
        "active_source",
        "modbus_i_p",
        "unique_id",
        "wifi_ssid",
    }
)


def display_field(key: str, value: Any, *, country_code: int | None = None) -> Any:
    """Human-readable display value for diagnostics bundles."""
    if value is None:
        return None
    if key == "shift_mode":
        try:
            return OperatingMode(value).name.replace("_", " ").title()
        except ValueError:
            return f"Unknown mode ({value})"
    if key == "grid_charging":
        return {0: "Off", 1: "On"}.get(value, f"Unknown ({value})")
    if key == "country":
        return country_name(value) or f"Country code {value}"
    if key == "grid_profile":
        profile, _ = profile_info(value, country_code)
        return profile or f"Unknown profile ({value})"
    if key == "modbus_choose":
        try:
            return ModbusMode(value).name
        except ValueError:
            return f"Unknown mode ({value})"
    return value if not isinstance(value, str) or len(value) <= 255 else "Available"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    coordinator = getattr(entry, "runtime_data", None)
    entry_info = async_redact_data(
        {
            "title": entry.title,
            "version": entry.version,
            "unique_id": entry.unique_id,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        _TO_REDACT,
    )
    if coordinator is None:
        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "entry": entry_info,
            "loaded": False,
        }

    state = coordinator.data
    sample_age = (
        round(time.monotonic() - coordinator.sample_monotonic, 2)
        if coordinator.sample_monotonic is not None
        else None
    )
    connection = async_redact_data(
        {
            "running": coordinator.running,
            "connected": bool(coordinator.client and coordinator.client.connected),
            "last_update_success": coordinator.last_update_success,
            "proxy_pinned": bool(coordinator._proxy_source()),
            "proxy_source": coordinator._proxy_source() or None,
            "active_source": state.proxy_source,
            "rssi_at_connect": state.rssi_at_connect,
            "sample_count": state.sample_count,
            "connection_count": state.connection_count,
            "failure_count": state.failure_count,
            "connected_since": _iso(state.connected_since),
            "last_error": state.last_error,
            "last_error_at": _iso(state.last_error_at),
            "battery_sample_age_s": sample_age,
            "read_duration_s": state.read_duration_s,
            "control_busy": state.control_busy,
        },
        _TO_REDACT,
    )

    readings_dict: dict[str, Any] = {}
    if state.readings is not None:
        readings_dict = asdict(state.readings)
        readings_dict["grid_import_power"] = state.readings.grid_import_power
        readings_dict["grid_export_power"] = state.readings.grid_export_power
        readings_dict["battery_charge_power"] = state.readings.battery_charge_power
        readings_dict["battery_discharge_power"] = state.readings.battery_discharge_power
        readings_dict["battery_net_power"] = state.readings.battery_net_power
    readings_dict["battery_sample_at"] = _iso(state.battery_sample_at)
    readings_dict["wifi_ssid"] = state.wifi_ssid
    readings_dict["wifi_read_at"] = _iso(state.wifi_read_at)

    electrical_dict: dict[str, Any] | None = None
    if state.electrical is not None:
        electrical_dict = {
            "inverter_ac_voltage": state.electrical.inverter_ac_voltage,
            "inverter_ac_current_raw": state.electrical.inverter_ac_current_raw,
            "pv1_voltage": state.electrical.pv1_voltage,
            "pv1_current": state.electrical.pv1_current,
            "pv2_voltage": state.electrical.pv2_voltage,
            "pv2_current": state.electrical.pv2_current,
            "read_at": _iso(state.electrical_read_at),
            # Redact hardware battery pack serials with stable anonymous aliases.
            "packs": [
                {
                    "pack": f"pack_{idx}",
                    "voltage_v": pack.voltage_v,
                    "current_raw_a": pack.current_raw_a,
                }
                for idx, pack in enumerate(state.electrical.packs, start=1)
            ],
        }

    country_sample = state.fields.get("country")
    country_code = (
        country_sample.value
        if country_sample is not None and isinstance(country_sample.value, int)
        else None
    )
    fields_out: dict[str, Any] = {}
    for key, sample in sorted(state.fields.items()):
        redacted = key in _TO_REDACT and sample.value is not None
        value: Any = "**REDACTED**" if redacted else sample.value
        fields_out[key] = {
            "value": value,
            "display": value if redacted else display_field(key, value, country_code=country_code),
            "read_at": _iso(sample.read_at),
        }

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "entry": entry_info,
        "loaded": True,
        "connection": connection,
        "readings": async_redact_data(readings_dict, _TO_REDACT),
        "electrical": electrical_dict,
        "fields": fields_out,
    }
