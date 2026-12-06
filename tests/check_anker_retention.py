"""Run in HA's Python against staged code; no BLE connections or device actions."""
import asyncio
from datetime import datetime, timedelta, timezone
import sys
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
from homeassistant.core import HomeAssistant
from anker_solix_local.coordinator import X1Coordinator
from anker_solix_local.sensor import X1Sensor, X1Diagnostic, DESCRIPTIONS
from anker_solix_local.binary_sensor import X1Available
from anker_solix_local.diagnostics import FIELDS


async def main():
    c = object.__new__(X1Coordinator)
    c.entry = SimpleNamespace(unique_id='test', options={'battery_sign': 1})
    c.config_entry = None
    c.last_update_success = False
    c.data = {}
    c.source = 'test-proxy'
    c.rssi = -80
    c.connection_count = 1
    c.failure_count = 0
    sensors = [X1Sensor(c, *next(d for d in DESCRIPTIONS if d[0] == key))
               for key in ('soc_percent', 'battery_power', 'inverter_ac_voltage',
                           'grid_profile', 'wifi_ssid')]
    diagnostic = X1Diagnostic(c, FIELDS['country'])
    sensors.append(diagnostic)
    connectivity = X1Available(c)
    assert all(not s.available and s.native_value is None for s in sensors)
    assert not connectivity.is_on
    timestamp = datetime.now(timezone.utc)
    c.last_update_success = True
    c.data = {'soc_percent': 80.0, 'battery_power_w': 120,
              'battery_sample_time': timestamp, 'inverter_ac_voltage': 229.7,
              'voltage_sample_time': timestamp, 'grid_profile_code': 22,
              'grid_profile_read_at': timestamp, 'wifi_ssid': 'test-network',
              'wifi_read_at': timestamp,
              'diagnostics': {'country': {'value': 20, 'read_at': timestamp}}}
    old_values = [s.native_value for s in sensors]
    old_attrs = [s.extra_state_attributes for s in sensors]
    assert all(s.available and s.telemetry_fresh for s in sensors)
    assert connectivity.is_on
    hass = HomeAssistant('/tmp/anker-retention-test')
    battery = sensors[0]
    battery.hass = hass
    battery.entity_id = 'sensor.test_battery'
    battery.async_write_ha_state()
    assert hass.states.get(battery.entity_id).state == '80.0'
    # Coordinator errors and missing optional responses cannot erase known readings.
    c.last_update_success = False
    c.data = {}
    assert [s.native_value for s in sensors] == old_values
    assert all(s.available and not s.telemetry_fresh for s in sensors)
    assert all(s.extra_state_attributes['value_retained'] for s in sensors)
    assert diagnostic.extra_state_attributes['last_read'] == timestamp.isoformat()
    assert sensors[1].extra_state_attributes['sample_received_at'] == timestamp.isoformat()
    assert not connectivity.is_on
    battery.async_write_ha_state()
    assert hass.states.get(battery.entity_id).state == '80.0'
    assert hass.states.get(battery.entity_id).attributes['value_retained']
    # Fresh recovery jumps directly to the latest value, including valid zeroes.
    c.last_update_success = True
    c.data = {'soc_percent': 0.0, 'battery_power_w': 0, 'battery_sample_time': timestamp}
    assert battery.native_value == 0.0 and battery.available
    assert sensors[1].native_value == 0 and sensors[1].available
    battery.async_write_ha_state()
    assert hass.states.get(battery.entity_id).state == '0.0'
    assert not hass.states.get(battery.entity_id).attributes['value_retained']
    # Per-field stale cutoffs still describe freshness; they do not hide cached values.
    c.data.update({'inverter_ac_voltage': 220, 'voltage_sample_time': timestamp - timedelta(seconds=21),
                   'grid_profile_code': 250, 'grid_profile_read_at': timestamp - timedelta(seconds=91)})
    assert sensors[2].native_value == old_values[2] and not sensors[2].telemetry_fresh
    assert sensors[3].native_value == old_values[3] and not sensors[3].telemetry_fresh
    c.data['voltage_sample_time'] = datetime.now(timezone.utc)
    c.data['grid_profile_read_at'] = datetime.now(timezone.utc)
    assert sensors[2].native_value == 220
    assert sensors[3].native_value == 'Unknown profile (250)'
    # A new entity/restart must wait for an actual successful measurement.
    c.last_update_success = False
    fresh_entity = X1Sensor(c, *next(d for d in DESCRIPTIONS if d[0] == 'soc_percent'))
    assert not fresh_entity.available and fresh_entity.native_value is None
    print('PASS: startup, disconnect, missing responses, stale fields, metadata, recovery, zero values, and real HA state rendering')


asyncio.run(main())
