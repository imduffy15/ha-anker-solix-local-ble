"""Tests for sensor, binary_sensor, select, number, switch, and text entities."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from homeassistant.components.sensor import SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import pytest

from custom_components.anker_solix_local.binary_sensor import X1Available
from custom_components.anker_solix_local.ble.properties import PropertyValue
from custom_components.anker_solix_local.controls import CONTROL_MAP, CONTROLS
from custom_components.anker_solix_local.coordinator import X1Coordinator
from custom_components.anker_solix_local.diagnostics import (
    ENABLED_BY_DEFAULT_DIAGNOSTICS,
    FIELD_DEFINITIONS,
    FIELDS,
)
from custom_components.anker_solix_local.grid_profiles import GRID_PROFILES, profile_info
from custom_components.anker_solix_local.number import X1Number
from custom_components.anker_solix_local.select import X1ConfigurationSelect, X1Select
from custom_components.anker_solix_local.sensor import DESCRIPTIONS, X1Diagnostic, X1Sensor
from custom_components.anker_solix_local.switch import X1Switch
from custom_components.anker_solix_local.text import X1Text
from custom_components.anker_solix_local.timezone import timezone_names, timezone_settings
from tests.conftest import make_fake_entry


def _make_coord(options=None) -> X1Coordinator:
    c = object.__new__(X1Coordinator)
    c.entry = make_fake_entry(options=options or {})  # type: ignore[assignment]
    c.config_entry = None
    c.running = True
    c.last_update_success = False
    c.data = {}
    c.source = "test-proxy"
    c.rssi = -72
    c.connection_count = 1
    c.failure_count = 0
    c.sample_count = 5
    c.last_error = None
    c.control_busy = False
    c.control_tasks = set()
    c.profile_data = {}
    c.field_data = {}
    c.field_due = {}
    c.io_lock = __import__("asyncio").Lock()
    c.async_update_listeners = Mock()  # type: ignore[method-assign]
    c._watchdog = Mock()  # type: ignore[method-assign]
    c.async_set_updated_data = lambda data: setattr(c, "data", data)  # type: ignore[method-assign]
    return c


async def test_sensor_retention_zeroes_freshness_and_ha_rendering(tmp_path) -> None:
    c = _make_coord(options={"battery_sign": 1})
    sensors = [
        X1Sensor(c, *next(d for d in DESCRIPTIONS if d[0] == key))
        for key in (
            "soc_percent",
            "battery_power",
            "inverter_ac_voltage",
            "grid_profile",
            "wifi_ssid",
        )
    ]
    diagnostic = X1Diagnostic(c, FIELDS["country"])
    sensors.append(diagnostic)
    connectivity = X1Available(c)

    # Startup waits for first valid sample
    assert all(not s.available and s.native_value is None for s in sensors)
    assert connectivity.available and not connectivity.is_on

    # Live data arrives
    now = datetime.now(UTC)
    c.last_update_success = True
    c.data = {
        "soc_percent": 80.0,
        "battery_power_w": 120,
        "battery_sample_time": now,
        "inverter_ac_voltage": 229.7,
        "voltage_sample_time": now,
        "grid_profile_code": 22,
        "grid_profile_read_at": now,
        "wifi_ssid": "test-network",
        "wifi_read_at": now,
        "diagnostics": {"country": {"value": 20, "read_at": now}},
    }
    old_values = [s.native_value for s in sensors]
    assert all(s.available and s.telemetry_fresh for s in sensors)
    assert connectivity.is_on
    assert connectivity.extra_state_attributes["rssi_at_connect"] == -72

    hass = HomeAssistant(str(tmp_path))
    hass.data["integrations"] = {}
    battery = sensors[0]
    battery.hass = hass
    battery.entity_id = "sensor.test_battery"
    battery.async_write_ha_state()
    assert hass.states.get(battery.entity_id).state == "80.0"

    # Disconnect retains last valid reading and marks value_retained
    c.last_update_success = False
    c.data = {}
    assert [s.native_value for s in sensors] == old_values
    assert all(s.available and not s.telemetry_fresh for s in sensors)
    assert all(s.extra_state_attributes["value_retained"] for s in sensors)
    assert diagnostic.extra_state_attributes["last_read"] == now.isoformat()
    assert sensors[1].extra_state_attributes["sample_received_at"] == now.isoformat()
    assert not connectivity.is_on
    battery.async_write_ha_state()
    assert hass.states.get(battery.entity_id).state == "80.0"
    assert hass.states.get(battery.entity_id).attributes["value_retained"]

    # Recovery updates directly including valid zeroes
    c.last_update_success = True
    c.data = {"soc_percent": 0.0, "battery_power_w": 0, "battery_sample_time": now}
    assert battery.native_value == 0.0 and battery.available
    assert sensors[1].native_value == 0 and sensors[1].available
    battery.async_write_ha_state()
    assert hass.states.get(battery.entity_id).state == "0.0"
    assert not hass.states.get(battery.entity_id).attributes["value_retained"]

    # Per-field stale cutoffs
    c.data.update(
        {
            "inverter_ac_voltage": 220,
            "voltage_sample_time": now - timedelta(seconds=21),
            "grid_profile_code": 250,
            "grid_profile_read_at": now - timedelta(seconds=91),
        }
    )
    assert sensors[2].native_value == old_values[2] and not sensors[2].telemetry_fresh
    assert sensors[3].native_value == old_values[3] and not sensors[3].telemetry_fresh
    c.data["voltage_sample_time"] = datetime.now(UTC)
    c.data["grid_profile_read_at"] = datetime.now(UTC)
    assert sensors[2].native_value == 220
    assert sensors[3].native_value == "Unknown profile (250)"


def test_sensor_state_classes_device_info_and_disabled_by_default() -> None:
    c = _make_coord()
    rssi = X1Sensor(c, *next(d for d in DESCRIPTIONS if d[0] == "rssi_at_connect"))
    assert rssi.state_class == SensorStateClass.MEASUREMENT
    samples = X1Sensor(c, *next(d for d in DESCRIPTIONS if d[0] == "sample_count"))
    assert samples.state_class == SensorStateClass.TOTAL_INCREASING
    assert rssi.device_info is not None
    assert ("bluetooth", "30:76:f5:00:00:01") in rssi.device_info["connections"]

    enabled_diag = X1Diagnostic(c, FIELDS["shift_mode"])
    raw_diag = X1Diagnostic(c, FIELDS["config_flag1"])
    assert enabled_diag.entity_registry_enabled_default is True
    assert raw_diag.entity_registry_enabled_default is False
    assert set(ENABLED_BY_DEFAULT_DIAGNOSTICS).issubset(FIELDS)


async def test_all_controls_validation_and_configuration_selects() -> None:
    c = _make_coord()
    c.last_update_success = True
    c.data = {"battery_power_w": 123}
    c.client = SimpleNamespace(  # type: ignore[assignment]
        connected=True,
        set_verified_settings=AsyncMock(
            side_effect=lambda items: [PropertyValue(p, p.encode_value(v)) for p, v in items]
        ),
    )

    cls_map = {"number": X1Number, "select": X1Select, "switch": X1Switch, "text": X1Text}
    for definition in CONTROLS:
        sample = (
            "192.0.2.1"
            if definition.platform == "text"
            else True
            if definition.platform == "switch"
            else definition.options[0][1]
            if definition.platform == "select"
            else definition.minimum
        )
        raw = definition.encode(sample)
        c.field_data[definition.key] = {
            "value": "192.0.2.1" if definition.platform == "text" else raw,
            "read_at": datetime.now(UTC),
        }
        c.data["diagnostics"] = dict(c.field_data)
        entity = cls_map[definition.platform](c, definition)
        assert entity.available
        assert entity.state is not None
        await entity.write(sample)
        assert c.data["battery_power_w"] == 123
        c.field_data[definition.key]["read_at"] = datetime.now(UTC) - timedelta(seconds=700)
        assert not entity.available

    # Invalid values raise ServiceValidationError
    num_entity = X1Number(c, CONTROL_MAP["software_power_export_limit_input"])
    for bad in (True, 0.05, -1, 100.1, float("nan"), float("inf")):
        with pytest.raises(ServiceValidationError):
            await num_entity.write(bad)

    text_entity = X1Text(c, CONTROL_MAP["modbus_i_p"])
    with pytest.raises(ServiceValidationError):
        await text_entity.async_set_value("not-an-ip")

    assert CONTROL_MAP["software_power_export_limit_input"].encode(45.6) == 456
    assert CONTROL_MAP["modbus_baud_rate"].encode("115200") == 5
    assert CONTROL_MAP["heat_pump_mode"].encode("Automatic") == 1
    assert CONTROL_MAP["shift_mode"].decode(255) is None
    assert CONTROL_MAP["grid_charging"].decode(65535) is None

    # Grid profile EU region guard & timezone validation
    now = datetime.now(UTC)
    c.data.update(
        {
            "grid_profile_code": 22,
            "grid_profile_read_at": now,
            "diagnostics": {
                "country": {"value": 20, "read_at": now},
                "region_spec": {"value": 1, "read_at": now},
                "time_zone_setting": {"value": "Europe/Dublin", "read_at": now},
                "posix": {"value": "IST-1GMT0,M10.5.0,M3.5.0/1", "read_at": now},
            },
        }
    )
    grid_sel = X1ConfigurationSelect(
        c, "grid_profile", "Country and grid profile", list(GRID_PROFILES)
    )
    assert grid_sel.available and grid_sel.current_option == "Ireland / EN50549_1_IRL"
    await grid_sel.async_select_option("Germany / VDE-AR-N 4105")

    # Non-EU hardware refuses EU grid profile writes
    c.data["diagnostics"]["region_spec"]["value"] = 2
    with pytest.raises(HomeAssistantError, match="different hardware region"):
        await grid_sel.async_select_option("Germany / VDE-AR-N 4105")
    with pytest.raises(ServiceValidationError):
        await grid_sel.async_select_option("Nonexistent")

    # Timezone & profile helpers
    assert "Europe/Dublin" in timezone_names()
    for invalid in ("../../etc/passwd", "Europe/Fake", "localtime"):
        with pytest.raises(ValueError):
            timezone_settings(invalid)
    tz = timezone_settings("Europe/Dublin")
    assert tz["time_zone_setting"][1] == b"Europe/Dublin"
    assert tz["posix"][1] == b"IST-1GMT0,M10.5.0,M3.5.0/1"

    assert profile_info(22) == ("EN50549_1_IRL", "Ireland")
    assert profile_info(4) == ("G99", "United Kingdom")
    assert profile_info(3) == ("VDE-AR-N 4105", None)
    assert profile_info(3, 1) == ("VDE-AR-N 4105", "Germany")
    assert profile_info(999) == (None, None)
    assert len({row[0] for row in FIELD_DEFINITIONS}) == len(FIELD_DEFINITIONS)


async def test_platform_setup_entries_and_dynamic_pack_discovery(tmp_path) -> None:
    from custom_components.anker_solix_local import (
        binary_sensor as bs_mod,
        number as num_mod,
        select as sel_mod,
        sensor as sen_mod,
        switch as sw_mod,
        text as txt_mod,
    )

    hass = HomeAssistant(str(tmp_path))
    c = _make_coord()
    listeners = []
    c.async_add_listener = lambda cb: listeners.append(cb) or (lambda: None)  # type: ignore[method-assign]
    entry = c.entry
    entry.runtime_data = c
    entry.async_on_unload = Mock()

    added_sensors = []
    await sen_mod.async_setup_entry(hass, entry, lambda ents: added_sensors.extend(ents))  # type: ignore[arg-type]
    initial_count = len(added_sensors)
    assert initial_count == len(DESCRIPTIONS) + len(FIELD_DEFINITIONS)

    # Dynamic battery pack discovery adds voltage & current entities once per serial
    c.data["pack_ak70001234_voltage"] = 448.0
    c.data["pack_ak70001234_current_raw"] = 1.5
    for cb in listeners:
        cb()
    assert len(added_sensors) == initial_count + 2
    for cb in listeners:
        cb()
    assert len(added_sensors) == initial_count + 2

    # Other platform setups
    for mod in (bs_mod, num_mod, sel_mod, sw_mod, txt_mod):
        ents = []
        await mod.async_setup_entry(hass, entry, lambda items, out=ents: out.extend(items))  # type: ignore[arg-type]
        assert ents

    # Exercise platform write wrappers
    c.last_update_success = True
    c.client = SimpleNamespace(  # type: ignore[assignment]
        connected=True,
        set_verified_settings=AsyncMock(
            side_effect=lambda items: [PropertyValue(p, p.encode_value(v)) for p, v in items]
        ),
    )
    sw = X1Switch(c, CONTROL_MAP["grid_charging"])
    await sw.async_turn_on()
    await sw.async_turn_off()
    num = X1Number(c, CONTROL_MAP["battery_reserve"])
    await num.async_set_native_value(30)
    sel = X1Select(c, CONTROL_MAP["modbus_choose"])
    await sel.async_select_option("TCP")
    tz_sel = X1ConfigurationSelect(c, "time_zone_setting", "Timezone", ["Europe/Dublin"])
    tz_sel.hass = hass
    await tz_sel.async_select_option("Europe/Dublin")
    assert c.field_data["time_zone_setting"]["value"] == "Europe/Dublin"
