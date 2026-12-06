"""Diagnostic properties and Home Assistant diagnostics download for Anker SOLIX X1.

Codes/units without verified semantics remain explicitly raw diagnostics.
Rejected queries and credentials are not polled. No setting writes are used.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import time
from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data

from .ble.errors import ProtocolError
from .ble.properties import ModbusMode, OperatingMode, PropertyValue
from .const import CONF_ADDRESS, CONF_PROXY_SOURCE, CONF_USER_ID
from .grid_profiles import country_name

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

# key, label, code, wire type, mode, interval seconds
FIELD_DEFINITIONS: tuple[tuple[str, str, int, int, int, int], ...] = (
    ("dred_status", "DRED status raw", 23, 2, 1, 60),
    ("fast_stop", "Fast stop status code", 341, 2, 1, 60),
    ("grid_charging", "Grid charging", 3, 2, 2, 60),
    ("power_on_or_off", "Power on or off raw", 526, 1, 2, 60),
    ("real_grid_state", "Grid state code", 16, 2, 1, 60),
    ("real_time_system_fault_count", "System fault count raw", 57345, 2, 1, 60),
    ("shift_mode", "Operating mode", 0, 2, 2, 60),
    ("system_grid_state", "System grid state code", 3, 2, 1, 60),
    ("x1_allow_charge", "X1 allow charge raw", 80, 2, 2, 60),
    ("a5103_peak_shaving_value", "A5103 peak shaving value raw", 40, 3, 2, 300),
    ("ac_breaker_max_input_current", "AC breaker maximum input current code", 106, 2, 2, 300),
    ("advance_a_f_c_i", "Advance AFCI raw", 33, 2, 2, 300),
    ("advance_d_r_e_d", "Advance DRED raw", 35, 2, 2, 300),
    ("advance_r_s_d", "Advance RSD raw", 34, 2, 2, 300),
    ("auto_disaster", "Auto disaster raw", 6, 2, 2, 300),
    ("backup_mode", "Backup mode raw", 9, 1, 2, 300),
    ("battery_reserve", "Battery reserve", 1, 2, 2, 300),
    ("cls_max_input_current", "CLS max input current raw", 642, 2, 2, 300),
    ("cls_max_output_current", "CLS max output current raw", 643, 2, 2, 300),
    ("cls_state", "CLS state raw", 352, 2, 1, 300),
    ("config_flag1", "Config flag1 raw", 527, 1, 2, 300),
    ("config_flag2", "Config flag2 raw", 528, 1, 2, 300),
    ("config_flag3", "Config flag3 raw", 529, 1, 2, 300),
    ("config_flag4", "Config flag4 raw", 530, 1, 2, 300),
    ("connect4_g_state", "Connect4 gstate raw", 532, 2, 2, 300),
    ("country", "Configured country", 521, 1, 2, 300),
    ("dry_node_position", "Dry node position raw", 522, 1, 2, 300),
    ("grid_meter_position", "Grid meter position raw", 523, 1, 2, 300),
    ("grid_sensitivity", "Grid sensitivity raw", 2505, 2, 2, 300),
    ("grid_sensitivity_value", "Grid sensitivity value raw", 2542, 2, 2, 300),
    (
        "hardware_power_export_limit_enable",
        "Hardware power export limit enable raw",
        2514,
        2,
        2,
        300,
    ),
    ("hardware_power_export_limit_input", "Hardware power export limit input raw", 2515, 2, 2, 300),
    ("heat_pump_active_rate_power", "Heat pump active rate power raw", 59, 2, 2, 300),
    ("heat_pump_active_time", "Heat pump active time raw", 62, 2, 2, 300),
    ("heat_pump_mode", "Heat pump mode raw", 60, 2, 2, 300),
    ("heat_pump_s_g_enable", "Heat pump sgenable raw", 57, 2, 2, 300),
    (
        "heat_pump_starting_protection_delay",
        "Heat pump starting protection delay raw",
        63,
        2,
        2,
        300,
    ),
    ("heat_pump_work", "Heat pump work raw", 58, 2, 2, 300),
    ("intelligent_port_configuration", "Intelligent port configuration raw", 5501, 2, 2, 300),
    ("manual_backup_power", "Manual backup schedule", 61452, 0, 2, 300),
    ("manual_backup_power_enable", "Manual backup power enable raw", 5, 2, 2, 300),
    ("meter_location", "Meter location raw", 5500, 2, 2, 300),
    ("meter_type", "Meter type raw", 28, 2, 1, 300),
    ("min_pack_soc", "Minimum pack SOC raw", 24, 2, 1, 300),
    ("modbus_baud_rate", "Modbus baud rate code", 91, 2, 2, 300),
    ("modbus_choose", "Modbus mode", 86, 2, 2, 300),
    ("modbus_i_p", "Modbus IP", 87, 3, 2, 300),
    ("modbus_port", "Modbus port raw", 89, 2, 2, 300),
    ("modbus_slave_id", "Modbus slave ID raw", 90, 2, 2, 300),
    ("multi_modal_scanning_enabled", "Multi modal scanning enabled raw", 2567, 2, 2, 300),
    ("multi_modal_scanning_interval", "Multi modal scanning interval raw", 2568, 2, 2, 300),
    ("nec_on_state", "NEC on state raw", 625, 2, 2, 300),
    ("peak_shaving", "Peak shaving raw", 4, 2, 2, 300),
    ("peak_shaving_value", "Peak shaving value raw", 7, 2, 2, 300),
    ("posix", "Timezone rule", 61450, 0, 2, 300),
    ("real_network_type", "Real network type raw", 337, 2, 1, 300),
    ("region_spec", "Region spec raw", 520, 1, 2, 300),
    ("set_connection_way", "Set connection way raw", 61440, 1, 2, 300),
    ("set_n_e_c_number", "Set necnumber raw", 626, 2, 2, 300),
    (
        "software_power_export_limit_enable",
        "Software power export limit enable raw",
        2516,
        2,
        2,
        300,
    ),
    ("software_power_export_limit_input", "Software power export limit input raw", 2517, 2, 2, 300),
    ("solar_meter_position", "Solar meter position raw", 524, 1, 2, 300),
    ("support_function", "Support function raw", 342, 2, 1, 300),
    ("switch_fast_stop_or_en_w_g", "Switch fast stop or en wg raw", 36, 2, 2, 300),
    ("third_party_pv_access_mode", "Third party PV access mode raw", 5504, 2, 2, 300),
    ("three_term_unbalance", "Three term unbalance raw", 2569, 2, 2, 300),
    ("time_zone_setting", "Timezone", 61449, 0, 2, 300),
    ("upgrade_type", "Upgrade type raw", 57348, 1, 1, 300),
    ("support_function2", "Supported functions 2 raw", 344, 3, 1, 300),
    ("system_status", "System status code", 0, 2, 1, 60),
    ("bat_state", "Battery status code", 2, 2, 1, 60),
    ("pv_state", "Solar status code", 4, 2, 1, 60),
    ("self_check_status", "Self check status code", 335, 2, 1, 300),
    ("ev_charger_online_num", "Anker EV chargers online", 158, 2, 1, 300),
)

FIELDS = {row[0]: row for row in FIELD_DEFINITIONS}

# High-value diagnostic sensors enabled by default on new installs.
# Low-level undocumented registers stay available to enable on demand and are
# still included in Home Assistant's downloadable diagnostics bundle.
ENABLED_BY_DEFAULT_DIAGNOSTICS: frozenset[str] = frozenset(
    {
        "bat_state",
        "battery_reserve",
        "country",
        "ev_charger_online_num",
        "fast_stop",
        "grid_charging",
        "manual_backup_power",
        "min_pack_soc",
        "modbus_choose",
        "modbus_i_p",
        "pv_state",
        "real_grid_state",
        "real_time_system_fault_count",
        "self_check_status",
        "shift_mode",
        "system_grid_state",
        "system_status",
        "time_zone_setting",
    }
)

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


def decode_field(key: str, value: PropertyValue) -> int | str:
    row = FIELDS[key]
    if row[3] == 0:
        result = value.as_text().rstrip("\x00")
        if key == "manual_backup_power":
            json.loads(result)  # Reject malformed structured configuration.
        return result
    if key == "modbus_i_p":
        return str(value.as_ipv4())
    number = value.as_int()
    if key == "battery_reserve" and not 0 <= number <= 100:
        raise ProtocolError("Invalid battery reserve")
    return number


def display_field(key: str, value: Any) -> Any:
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
    if key == "modbus_choose":
        try:
            return ModbusMode(value).name
        except ValueError:
            return f"Unknown mode ({value})"
    return value if not isinstance(value, str) or len(value) <= 255 else "Available"


def _serialize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _sanitize_readings(data: dict[str, Any]) -> dict[str, Any]:
    """Copy telemetry readings, redacting pack serial numbers and Wi-Fi SSID."""
    sanitized: dict[str, Any] = {}
    pack_aliases: dict[str, str] = {}
    for key, value in data.items():
        if key == "diagnostics":
            continue
        if key.startswith("pack_"):
            parts = key.split("_", 2)
            if len(parts) == 3:
                serial, suffix = parts[1], parts[2]
                alias = pack_aliases.setdefault(serial, f"pack_{len(pack_aliases) + 1}")
                sanitized[f"{alias}_{suffix}"] = _serialize_value(value)
                continue
        sanitized[key] = _serialize_value(value)
    return async_redact_data(sanitized, _TO_REDACT)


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
            "active_source": coordinator.source,
            "rssi_at_connect": coordinator.rssi,
            "sample_count": coordinator.sample_count,
            "connection_count": coordinator.connection_count,
            "failure_count": coordinator.failure_count,
            "connected_since": _serialize_value(coordinator.connected_since),
            "last_error": coordinator.last_error,
            "last_error_at": _serialize_value(coordinator.last_error_at),
            "battery_sample_age_s": sample_age,
            "control_busy": coordinator.control_busy,
        },
        _TO_REDACT,
    )
    raw_fields = coordinator.data.get("diagnostics", {})
    diagnostic_fields: dict[str, Any] = {}
    for key, item in sorted(raw_fields.items()):
        value = (
            "**REDACTED**"
            if key in _TO_REDACT and item.get("value") is not None
            else item.get("value")
        )
        diagnostic_fields[key] = {
            "value": value,
            "display": display_field(key, value) if key not in _TO_REDACT else value,
            "read_at": _serialize_value(item.get("read_at")),
        }
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "entry": entry_info,
        "loaded": True,
        "connection": connection,
        "readings": _sanitize_readings(coordinator.data),
        "diagnostics_fields": diagnostic_fields,
    }
