"""Registry of X1 status and setting properties polled on a slow schedule.

Each field is one BLE property identified by (code, mode). Mode 1 is live
status, mode 2 is a configuration value. Codes and units without verified
semantics stay raw. Names live in ``strings.json`` under the field key.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Literal

from .ble.errors import ProtocolError
from .ble.properties import Property, PropertyValue

STATUS = 1
SETTING = 2

FAST = 60
SLOW = 300

# Wire data types used by property reads.
BYTES, UINT8, UINT16, UINT32 = 0, 1, 2, 3

Decoder = Literal["int", "text", "json", "ipv4", "percent"]


@dataclass(frozen=True, slots=True)
class Field:
    """One polled property; ``key`` doubles as translation key and unique-id suffix."""

    key: str
    code: int
    data_type: int
    mode: int
    interval: int = SLOW
    decoder: Decoder = "int"
    sensor_enabled: bool = False

    @property
    def prop(self) -> Property:
        return Property(self.code, self.data_type, self.mode)

    def decode(self, value: PropertyValue) -> int | str:
        """Decode a property value; raise ``ProtocolError`` for malformed data."""
        try:
            if self.decoder in ("text", "json"):
                text = value.as_text().rstrip("\x00")
                if self.decoder == "json":
                    json.loads(text)
                return text
            if self.decoder == "ipv4":
                return str(value.as_ipv4())
        except ValueError as exc:  # UnicodeDecodeError and JSONDecodeError included
            raise ProtocolError(f"Invalid {self.key} value") from exc
        number = value.as_int()
        if self.decoder == "percent" and not 0 <= number <= 100:
            raise ProtocolError(f"Invalid {self.key} percentage")
        return number


def _f(
    key: str,
    code: int,
    data_type: int,
    mode: int,
    interval: int = SLOW,
    decoder: Decoder = "int",
    *,
    enabled: bool = False,
) -> Field:
    return Field(key, code, data_type, mode, interval, decoder, enabled)


FIELD_LIST: tuple[Field, ...] = (
    # Live status (mode 1).
    _f("system_status", 0x0000, UINT16, STATUS, FAST, enabled=True),
    _f("bat_state", 0x0002, UINT16, STATUS, FAST, enabled=True),
    _f("system_grid_state", 0x0003, UINT16, STATUS, FAST, enabled=True),
    _f("pv_state", 0x0004, UINT16, STATUS, FAST, enabled=True),
    _f("real_grid_state", 0x0010, UINT16, STATUS, FAST, enabled=True),
    _f("dred_status", 0x0017, UINT16, STATUS, FAST),
    _f("min_pack_soc", 0x0018, UINT16, STATUS, enabled=True),
    _f("meter_type", 0x001C, UINT16, STATUS),
    _f("ev_charger_online_num", 0x009E, UINT16, STATUS, enabled=True),
    _f("self_check_status", 0x014F, UINT16, STATUS, enabled=True),
    _f("real_network_type", 0x0151, UINT16, STATUS),
    _f("fast_stop", 0x0155, UINT16, STATUS, FAST, enabled=True),
    _f("support_function", 0x0156, UINT16, STATUS),
    _f("support_function2", 0x0158, UINT32, STATUS),
    _f("cls_state", 0x0160, UINT16, STATUS),
    _f("real_time_system_fault_count", 0xE001, UINT16, STATUS, FAST, enabled=True),
    _f("upgrade_type", 0xE004, UINT8, STATUS),
    # Settings (mode 2).
    _f("shift_mode", 0x0000, UINT16, SETTING, FAST),
    _f("battery_reserve", 0x0001, UINT16, SETTING, decoder="percent"),
    _f("grid_charging", 0x0003, UINT16, SETTING, FAST),
    _f("peak_shaving", 0x0004, UINT16, SETTING),
    _f("manual_backup_power_enable", 0x0005, UINT16, SETTING),
    _f("auto_disaster", 0x0006, UINT16, SETTING),
    _f("peak_shaving_value", 0x0007, UINT16, SETTING),
    _f("backup_mode", 0x0009, UINT8, SETTING),
    _f("advance_a_f_c_i", 0x0021, UINT16, SETTING),
    _f("advance_r_s_d", 0x0022, UINT16, SETTING),
    _f("advance_d_r_e_d", 0x0023, UINT16, SETTING),
    _f("switch_fast_stop_or_en_w_g", 0x0024, UINT16, SETTING),
    _f("a5103_peak_shaving_value", 0x0028, UINT32, SETTING),
    _f("heat_pump_s_g_enable", 0x0039, UINT16, SETTING),
    _f("heat_pump_work", 0x003A, UINT16, SETTING),
    _f("heat_pump_active_rate_power", 0x003B, UINT16, SETTING),
    _f("heat_pump_mode", 0x003C, UINT16, SETTING),
    _f("heat_pump_active_time", 0x003E, UINT16, SETTING),
    _f("heat_pump_starting_protection_delay", 0x003F, UINT16, SETTING),
    _f("x1_allow_charge", 0x0050, UINT16, SETTING, FAST),
    _f("modbus_choose", 0x0056, UINT16, SETTING),
    _f("modbus_i_p", 0x0057, UINT32, SETTING, decoder="ipv4"),
    _f("modbus_port", 0x0059, UINT16, SETTING),
    _f("modbus_slave_id", 0x005A, UINT16, SETTING),
    _f("modbus_baud_rate", 0x005B, UINT16, SETTING),
    _f("ac_breaker_max_input_current", 0x006A, UINT16, SETTING),
    _f("power_on_or_off", 0x020E, UINT8, SETTING, FAST),
    _f("region_spec", 0x0208, UINT8, SETTING),
    _f("country", 0x0209, UINT8, SETTING, enabled=True),
    _f("dry_node_position", 0x020A, UINT8, SETTING),
    _f("grid_meter_position", 0x020B, UINT8, SETTING),
    _f("solar_meter_position", 0x020C, UINT8, SETTING),
    _f("config_flag1", 0x020F, UINT8, SETTING),
    _f("config_flag2", 0x0210, UINT8, SETTING),
    _f("config_flag3", 0x0211, UINT8, SETTING),
    _f("config_flag4", 0x0212, UINT8, SETTING),
    _f("connect4_g_state", 0x0214, UINT16, SETTING),
    _f("nec_on_state", 0x0271, UINT16, SETTING),
    _f("set_n_e_c_number", 0x0272, UINT16, SETTING),
    _f("cls_max_input_current", 0x0282, UINT16, SETTING),
    _f("cls_max_output_current", 0x0283, UINT16, SETTING),
    _f("grid_sensitivity", 0x09C9, UINT16, SETTING),
    _f("hardware_power_export_limit_enable", 0x09D2, UINT16, SETTING),
    _f("hardware_power_export_limit_input", 0x09D3, UINT16, SETTING),
    _f("software_power_export_limit_enable", 0x09D4, UINT16, SETTING),
    _f("software_power_export_limit_input", 0x09D5, UINT16, SETTING),
    _f("grid_sensitivity_value", 0x09EE, UINT16, SETTING),
    _f("multi_modal_scanning_enabled", 0x0A07, UINT16, SETTING),
    _f("multi_modal_scanning_interval", 0x0A08, UINT16, SETTING),
    _f("three_term_unbalance", 0x0A09, UINT16, SETTING),
    _f("grid_profile", 0x0A0C, UINT8, SETTING, FAST, enabled=True),
    _f("meter_location", 0x157C, UINT16, SETTING),
    _f("intelligent_port_configuration", 0x157D, UINT16, SETTING),
    _f("third_party_pv_access_mode", 0x1580, UINT16, SETTING),
    _f("set_connection_way", 0xF000, UINT8, SETTING),
    _f("time_zone_setting", 0xF009, BYTES, SETTING, decoder="text"),
    _f("posix", 0xF00A, BYTES, SETTING, decoder="text"),
    _f("manual_backup_power", 0xF00C, BYTES, SETTING, decoder="json", enabled=True),
)

FIELDS: dict[str, Field] = {field.key: field for field in FIELD_LIST}

if len(FIELDS) != len(FIELD_LIST) or len({(f.code, f.mode) for f in FIELD_LIST}) != len(
    FIELD_LIST
):  # pragma: no cover - guarded by tests; fail fast on registry edits
    raise RuntimeError("Duplicate field key or (code, mode)")
