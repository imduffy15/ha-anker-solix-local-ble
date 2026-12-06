"""Read-only diagnostic properties for Anker SOLIX X1 (A5102).

Codes/units without verified semantics remain explicitly raw diagnostics.
Rejected queries and credentials are not polled. No setting writes are used.
"""
import json
from .ble.properties import OperatingMode, ModbusMode
from .ble.errors import ProtocolError
from .grid_profiles import country_name

# key, label, code, wire type, mode, interval seconds
FIELD_DEFINITIONS = (
    ('dred_status', 'Dred status raw', 23, 2, 1, 60),
    ('fast_stop', 'Fast stop status code', 341, 2, 1, 60),
    ('grid_charging', 'Grid charging', 3, 2, 2, 60),
    ('power_on_or_off', 'Power on or off raw', 526, 1, 2, 60),
    ('real_grid_state', 'Grid state code', 16, 2, 1, 60),
    ('real_time_system_fault_count', 'System fault count raw', 57345, 2, 1, 60),
    ('shift_mode', 'Operating mode', 0, 2, 2, 60),
    ('system_grid_state', 'System grid state code', 3, 2, 1, 60),
    ('x1_allow_charge', 'X1 allow charge raw', 80, 2, 2, 60),
    ('a5103_peak_shaving_value', 'A5103 peak shaving value raw', 40, 3, 2, 300),
    ('ac_breaker_max_input_current', 'AC breaker maximum input current code', 106, 2, 2, 300),
    ('advance_a_f_c_i', 'Advance afci raw', 33, 2, 2, 300),
    ('advance_d_r_e_d', 'Advance dred raw', 35, 2, 2, 300),
    ('advance_r_s_d', 'Advance rsd raw', 34, 2, 2, 300),
    ('auto_disaster', 'Auto disaster raw', 6, 2, 2, 300),
    ('backup_mode', 'Backup mode raw', 9, 1, 2, 300),
    ('battery_reserve', 'Battery reserve', 1, 2, 2, 300),
    ('cls_max_input_current', 'Cls max input current raw', 642, 2, 2, 300),
    ('cls_max_output_current', 'Cls max output current raw', 643, 2, 2, 300),
    ('cls_state', 'Cls state raw', 352, 2, 1, 300),
    ('config_flag1', 'Config flag1 raw', 527, 1, 2, 300),
    ('config_flag2', 'Config flag2 raw', 528, 1, 2, 300),
    ('config_flag3', 'Config flag3 raw', 529, 1, 2, 300),
    ('config_flag4', 'Config flag4 raw', 530, 1, 2, 300),
    ('connect4_g_state', 'Connect4 gstate raw', 532, 2, 2, 300),
    ('country', 'Configured country', 521, 1, 2, 300),
    ('dry_node_position', 'Dry node position raw', 522, 1, 2, 300),
    ('grid_meter_position', 'Grid meter position raw', 523, 1, 2, 300),
    ('grid_sensitivity', 'Grid sensitivity raw', 2505, 2, 2, 300),
    ('grid_sensitivity_value', 'Grid sensitivity value raw', 2542, 2, 2, 300),
    ('hardware_power_export_limit_enable', 'Hardware power export limit enable raw', 2514, 2, 2, 300),
    ('hardware_power_export_limit_input', 'Hardware power export limit input raw', 2515, 2, 2, 300),
    ('heat_pump_active_rate_power', 'Heat pump active rate power raw', 59, 2, 2, 300),
    ('heat_pump_active_time', 'Heat pump active time raw', 62, 2, 2, 300),
    ('heat_pump_mode', 'Heat pump mode raw', 60, 2, 2, 300),
    ('heat_pump_s_g_enable', 'Heat pump sgenable raw', 57, 2, 2, 300),
    ('heat_pump_starting_protection_delay', 'Heat pump starting protection delay raw', 63, 2, 2, 300),
    ('heat_pump_work', 'Heat pump work raw', 58, 2, 2, 300),
    ('intelligent_port_configuration', 'Intelligent port configuration raw', 5501, 2, 2, 300),
    ('manual_backup_power', 'Manual backup schedule', 61452, 0, 2, 300),
    ('manual_backup_power_enable', 'Manual backup power enable raw', 5, 2, 2, 300),
    ('meter_location', 'Meter location raw', 5500, 2, 2, 300),
    ('meter_type', 'Meter type raw', 28, 2, 1, 300),
    ('min_pack_soc', 'Minimum pack SOC raw', 24, 2, 1, 300),
    ('modbus_baud_rate', 'Modbus baud rate code', 91, 2, 2, 300),
    ('modbus_choose', 'Modbus mode', 86, 2, 2, 300),
    ('modbus_i_p', 'Modbus IP', 87, 3, 2, 300),
    ('modbus_port', 'Modbus port raw', 89, 2, 2, 300),
    ('modbus_slave_id', 'Modbus slave id raw', 90, 2, 2, 300),
    ('multi_modal_scanning_enabled', 'Multi modal scanning enabled raw', 2567, 2, 2, 300),
    ('multi_modal_scanning_interval', 'Multi modal scanning interval raw', 2568, 2, 2, 300),
    ('nec_on_state', 'Nec on state raw', 625, 2, 2, 300),
    ('peak_shaving', 'Peak shaving raw', 4, 2, 2, 300),
    ('peak_shaving_value', 'Peak shaving value raw', 7, 2, 2, 300),
    ('posix', 'Timezone rule', 61450, 0, 2, 300),
    ('real_network_type', 'Real network type raw', 337, 2, 1, 300),
    ('region_spec', 'Region spec raw', 520, 1, 2, 300),
    ('set_connection_way', 'Set connection way raw', 61440, 1, 2, 300),
    ('set_n_e_c_number', 'Set necnumber raw', 626, 2, 2, 300),
    ('software_power_export_limit_enable', 'Software power export limit enable raw', 2516, 2, 2, 300),
    ('software_power_export_limit_input', 'Software power export limit input raw', 2517, 2, 2, 300),
    ('solar_meter_position', 'Solar meter position raw', 524, 1, 2, 300),
    ('support_function', 'Support function raw', 342, 2, 1, 300),
    ('switch_fast_stop_or_en_w_g', 'Switch fast stop or en wg raw', 36, 2, 2, 300),
    ('third_party_pv_access_mode', 'Third party pv access mode raw', 5504, 2, 2, 300),
    ('three_term_unbalance', 'Three term unbalance raw', 2569, 2, 2, 300),
    ('time_zone_setting', 'Timezone', 61449, 0, 2, 300),
    ('upgrade_type', 'Upgrade type raw', 57348, 1, 1, 300),
    ('support_function2', 'Supported functions 2 raw', 344, 3, 1, 300),
    ('system_status', 'System status code', 0, 2, 1, 60),
    ('bat_state', 'Battery status code', 2, 2, 1, 60),
    ('pv_state', 'Solar status code', 4, 2, 1, 60),
    ('self_check_status', 'Self check status code', 335, 2, 1, 300),
    ('ev_charger_online_num', 'Anker EV chargers online', 158, 2, 1, 300),
)

FIELDS = {row[0]: row for row in FIELD_DEFINITIONS}


def decode_field(key, value):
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


def display_field(key, value):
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
