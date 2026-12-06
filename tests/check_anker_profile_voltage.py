"""Run in HA's Python against a staged integration; never contacts devices."""
import asyncio
from datetime import datetime, timedelta, timezone
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, sys.argv[1])
from anker_solix_local.ble.voltage import decode_voltages, VOLTAGE_KEYS, CURRENT_KEYS, ELECTRICAL_KEYS
from anker_solix_local.ble.errors import ProtocolError
from anker_solix_local.ble.properties import PropertyValue
from anker_solix_local.coordinator import X1Coordinator, GRID_PROFILE
from anker_solix_local.sensor import X1Sensor, DESCRIPTIONS

# Captured type-4 response with serial replaced by zeros; preserve wire values.
record = bytes.fromhex('a21d04') + bytes(16) + bytes.fromhex('f908b0febd078900db076b00')
packet = bytes.fromhex('a10131') + record
expected = {**dict(zip(VOLTAGE_KEYS, (229.7, 198.1, 201.1))), **dict(zip(CURRENT_KEYS, (-3.36, 1.37, 1.07)))}
assert decode_voltages(packet) == expected
assert decode_voltages(bytes.fromhex('a10131')) == dict.fromkeys(ELECTRICAL_KEYS)
# Unknown device types do not become invented phase measurements.
assert decode_voltages(bytes.fromhex('a10131a20107')) == dict.fromkeys(ELECTRICAL_KEYS)
for invalid in (b'', packet[:-1], packet + record, packet + b'\xa3',
                packet[:22] + b'\xff\xff' + packet[24:]):
    try:
        decode_voltages(invalid)
    except ProtocolError:
        pass
    else:
        raise AssertionError('Invalid voltage payload was accepted')

# Dynamic battery identity is tied to serial, not packet order.
pack = bytes.fromhex('a31506') + b'TESTPACK00000001' + bytes.fromhex('80110300')
assert decode_voltages(packet + pack)['pack_testpack00000001_voltage'] == 448.0
assert decode_voltages(packet + pack)['pack_testpack00000001_current_raw'] == 0.03
try:
    decode_voltages(packet + pack + pack)
except ProtocolError:
    pass
else:
    raise AssertionError('Duplicate battery identity accepted')

async def main():
    c = object.__new__(X1Coordinator)
    c.entry = SimpleNamespace(unique_id='test', options={})
    c.config_entry = None
    c.last_update_success = True
    c.data = {'battery_power_w': 120}
    c.voltage_data = {}
    c._watchdog = Mock()
    c.async_set_updated_data = lambda data: setattr(c, 'data', data)
    c.client = SimpleNamespace(
        read_property=AsyncMock(return_value=PropertyValue(GRID_PROFILE, b'\x16')),
        read_voltages=AsyncMock(return_value=expected.copy()),
    )
    await c._read_grid_profile()
    profile = X1Sensor(c, *next(d for d in DESCRIPTIONS if d[0] == 'grid_profile'))
    assert profile.native_value == 'EN50549_1_IRL' and profile.available
    assert profile.state == 'EN50549_1_IRL'  # Exercise HA's actual renderer, not only native_value.
    assert profile.extra_state_attributes['profile_code'] == 22
    # Every text diagnostic must render without numerical conversion.
    from anker_solix_local.sensor import X1Diagnostic
    from anker_solix_local.diagnostics import FIELDS
    for key, value in [('shift_mode', 1), ('grid_charging', 1), ('country', 20),
                       ('modbus_choose', 1), ('modbus_i_p', '0.0.0.0'),
                       ('time_zone_setting', 'Europe/Dublin'), ('manual_backup_power', '{}')]:
        c.data['diagnostics'] = {key: {'value': value, 'read_at': datetime.now(timezone.utc)}}
        entity = X1Diagnostic(c, FIELDS[key])
        assert entity.state is not None
    c.data['grid_profile_code'] = 24
    assert profile.native_value == 'G99_NI'
    assert profile.extra_state_attributes['country'] == 'United Kingdom'
    c.data['grid_profile_code'] = 250
    assert profile.native_value == 'Unknown profile (250)'
    c.data['grid_profile_read_at'] = datetime.now(timezone.utc) - timedelta(seconds=91)
    assert profile.available and not profile.telemetry_fresh
    c.client.read_property.side_effect = ProtocolError('test')
    await c._read_grid_profile()
    assert profile.native_value == 'Unknown profile (250)' and not profile.telemetry_fresh
    assert c.data['battery_power_w'] == 120
    await c._read_voltages()
    voltage = X1Sensor(c, *next(d for d in DESCRIPTIONS if d[0] == VOLTAGE_KEYS[0]))
    assert voltage.available and voltage.native_value == 229.7
    assert voltage.native_unit_of_measurement == 'V'
    assert voltage.state_class == 'measurement'
    c.data['voltage_sample_time'] = datetime.now(timezone.utc) - timedelta(seconds=21)
    assert voltage.available and not voltage.telemetry_fresh
    c.client.read_voltages.side_effect = ProtocolError('test')
    await c._read_voltages()
    assert voltage.available and not voltage.telemetry_fresh and voltage.native_value == 229.7
    assert c.data['battery_power_w'] == 120
    c.client.read_property.side_effect = asyncio.CancelledError
    try:
        await c._read_grid_profile()
    except asyncio.CancelledError:
        pass
    else:
        raise AssertionError('Shutdown cancellation was swallowed')
    from anker_solix_local.diagnostics import FIELD_DEFINITIONS, decode_field, display_field
    from anker_solix_local.sensor import X1Diagnostic
    from anker_solix_local.ble.properties import Property
    assert len({row[0] for row in FIELD_DEFINITIONS}) == len(FIELD_DEFINITIONS)
    assert all(row[3] in (0, 1, 2, 3) and row[4] in (1, 2) for row in FIELD_DEFINITIONS)
    assert display_field('shift_mode', 1) == 'Time Of Use'
    assert display_field('shift_mode', 255) == 'Unknown mode (255)'
    assert display_field('grid_charging', 2) == 'Unknown (2)'
    assert display_field('country', 1) == 'Germany'
    assert display_field('country', 2) == 'United Kingdom'
    assert display_field('country', 20) == 'Ireland'
    assert display_field('country', 999) == 'Country code 999'
    from anker_solix_local.grid_profiles import profile_info
    assert profile_info(22) == ('EN50549_1_IRL', 'Ireland')
    assert profile_info(4) == ('G99', 'United Kingdom')
    assert profile_info(3) == ('VDE-AR-N 4105', None)
    assert profile_info(3, 1) == ('VDE-AR-N 4105', 'Germany')
    assert profile_info(999) == (None, None)
    c.field_data = {}
    c.field_due = {row[0]: 0 for row in FIELD_DEFINITIONS}
    c.client.connected = True
    # Valid property replies contain their real width; deterministic fake for scheduler.
    async def read_property(prop):
        raw = b'test' if prop.data_type == 0 else (1).to_bytes({1:1,2:2,3:4}[prop.data_type], 'little')
        return PropertyValue(prop, raw)
    c.client.read_property = read_property
    await c._read_diagnostics()
    assert len(c.field_data) == 3
    assert c.data['battery_power_w'] == 120
    selected = next(row for row in FIELD_DEFINITIONS if row[0] in c.field_data)
    d = X1Diagnostic(c, selected)
    assert d.available
    assert d.state is not None
    c.data['diagnostics'][selected[0]]['read_at'] = datetime.now(timezone.utc) - timedelta(seconds=700)
    assert d.available and not d.telemetry_fresh
    # A schema error clears only that diagnostic, while cached battery data is unchanged.
    c.field_due = {row[0]: float('inf') for row in FIELD_DEFINITIONS}
    c.field_due[selected[0]] = 0
    c.client.read_property = AsyncMock(side_effect=ProtocolError('test'))
    await c._read_diagnostics()
    assert c.field_data[selected[0]]['value'] is None and c.data['battery_power_w'] == 120
    # Ensure unsigned power-flow replies retain watts; no float reinterpretation.
    from anker_solix_local.ble.readings import readings_from_properties
    flow = readings_from_properties([PropertyValue(Property(0x34,3,1), (420).to_bytes(4,'little'))])
    assert flow.solar_to_load_power == 420 and flow.battery_power_w is None
    print('PASS: captured voltage decoding, malformed/missing data, profile mapping, freshness, failure isolation, cancellation')

asyncio.run(main())
