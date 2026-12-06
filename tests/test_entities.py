"""Real Home Assistant entity, registry, service-call, and control validation tests."""

from __future__ import annotations

from datetime import UTC, datetime
import time
from unittest.mock import AsyncMock, patch

from homeassistant.components.number import ATTR_VALUE, SERVICE_SET_VALUE
from homeassistant.components.select import ATTR_OPTION, SERVICE_SELECT_OPTION
from homeassistant.components.switch import SERVICE_TURN_OFF, SERVICE_TURN_ON
from homeassistant.components.text import SERVICE_SET_VALUE as TEXT_SET_VALUE
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest

from custom_components.anker_solix_local.ble.properties import Property, PropertyValue
from custom_components.anker_solix_local.ble.readings import Readings
from custom_components.anker_solix_local.ble.voltage import ElectricalReadings, PackElectrical
from custom_components.anker_solix_local.const import DOMAIN
from custom_components.anker_solix_local.controls import (
    CONTROL_MAP,
    CONTROLS,
    REDUNDANT_SENSOR_KEYS,
)
from custom_components.anker_solix_local.coordinator import FieldSample, X1Coordinator
from custom_components.anker_solix_local.fields import FIELDS
from custom_components.anker_solix_local.grid_profiles import (
    GRID_PROFILES,
    country_name,
    profile_info,
)
from custom_components.anker_solix_local.timezone import timezone_names, timezone_settings
from tests.conftest import TEST_ADDRESS, make_config_entry


def _populate_live_state(coordinator: X1Coordinator) -> None:
    now = datetime.now(UTC)
    mono = time.monotonic()
    coordinator.source = "0C:8B:95:00:00:02"
    coordinator.rssi = -68
    coordinator.sample_monotonic = mono
    coordinator.sample_count = 10
    coordinator.connection_count = 1
    coordinator.failure_count = 2
    coordinator._readings = Readings(
        soc_percent=82.5,
        solar_power_w=2400.0,
        battery_power_w=900,
        grid_power_w=-400.0,
        load_power_w=1100.0,
        solar_energy_today_wh=6500.0,
        solar_energy_total_wh=125000.0,
        solar_to_load_power=1100,
        solar_to_battery_power=900,
        solar_to_grid_power=400,
        battery_to_load_power=0,
        battery_to_grid_power=0,
        grid_to_battery_power=0,
        grid_to_load_power=0,
        ev_charger_power=0,
        solar_to_ev_charger_power=0,
        grid_to_ev_charger_power=0,
        battery_to_ev_charger_power=0,
    )
    coordinator._battery_sample_at = now
    coordinator._read_duration_s = 0.42
    coordinator._electrical = ElectricalReadings(
        inverter_ac_voltage=231.4,
        inverter_ac_current_raw=-1.75,
        pv1_voltage=205.2,
        pv1_current=5.5,
        pv2_voltage=210.0,
        pv2_current=6.0,
        packs=(PackElectrical("BATPACK00001234", 448.2, 2.05),),
    )
    coordinator._electrical_read_at = now
    coordinator._electrical_monotonic = mono
    coordinator._wifi_ssid = "InverterWiFi"
    coordinator._wifi_read_at = now
    coordinator._wifi_monotonic = mono
    coordinator._fields = {
        "system_status": FieldSample(1, now, mono),
        "bat_state": FieldSample(2, now, mono),
        "pv_state": FieldSample(1, now, mono),
        "real_grid_state": FieldSample(1, now, mono),
        "system_grid_state": FieldSample(1, now, mono),
        "shift_mode": FieldSample(0, now, mono),
        "modbus_choose": FieldSample(1, now, mono),
        "modbus_baud_rate": FieldSample(0, now, mono),
        "heat_pump_mode": FieldSample(1, now, mono),
        "battery_reserve": FieldSample(20, now, mono),
        "peak_shaving_value": FieldSample(3000, now, mono),
        "modbus_port": FieldSample(502, now, mono),
        "modbus_slave_id": FieldSample(1, now, mono),
        "heat_pump_active_rate_power": FieldSample(1500, now, mono),
        "heat_pump_active_time": FieldSample(30, now, mono),
        "heat_pump_starting_protection_delay": FieldSample(10, now, mono),
        "software_power_export_limit_input": FieldSample(755, now, mono),
        "hardware_power_export_limit_input": FieldSample(1000, now, mono),
        "grid_charging": FieldSample(1, now, mono),
        "peak_shaving": FieldSample(0, now, mono),
        "manual_backup_power_enable": FieldSample(0, now, mono),
        "auto_disaster": FieldSample(1, now, mono),
        "heat_pump_s_g_enable": FieldSample(0, now, mono),
        "heat_pump_work": FieldSample(0, now, mono),
        "software_power_export_limit_enable": FieldSample(1, now, mono),
        "hardware_power_export_limit_enable": FieldSample(0, now, mono),
        "power_on_or_off": FieldSample(1, now, mono),
        "modbus_i_p": FieldSample("192.168.1.50", now, mono),
        "country": FieldSample(20, now, mono),
        "region_spec": FieldSample(1, now, mono),
        "grid_profile": FieldSample(22, now, mono),
        "time_zone_setting": FieldSample("Europe/Dublin", now, mono),
        "posix": FieldSample("IST-1GMT0,M10.5.0,M3.5.0/1", now, mono),
        "manual_backup_power": FieldSample("x" * 300, now, mono),
    }
    coordinator._publish_state(mark_success=True)


@pytest.mark.usefixtures("mock_bluetooth_dependency")
async def test_full_ha_setup_entities_derived_power_packs_and_honest_availability(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    entry = make_config_entry()
    entry.add_to_hass(hass)

    with patch.object(X1Coordinator, "_run", new=AsyncMock()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator: X1Coordinator = entry.runtime_data

        # Device registry has Bluetooth connection
        devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        assert len(devices) == 1
        assert (dr.CONNECTION_BLUETOOTH, dr.format_mac(TEST_ADDRESS)) in devices[0].connections

        # Zero duplicate diagnostic sensors for settings that already have controls
        reg_entries = er.async_entries_for_config_entry(entity_registry, entry.entry_id)
        sensor_unique_ids = {e.unique_id for e in reg_entries if e.domain == "sensor"}
        for key in REDUNDANT_SENSOR_KEYS:
            assert f"{TEST_ADDRESS}_{key}" not in sensor_unique_ids

        # Undocumented raw fields default to disabled; key status sensors default to enabled
        flag_entry = entity_registry.async_get_entity_id(
            "sensor", DOMAIN, f"{TEST_ADDRESS}_config_flag1"
        )
        assert flag_entry is not None
        assert (
            entity_registry.async_get(flag_entry).disabled_by
            is er.RegistryEntryDisabler.INTEGRATION
        )  # type: ignore[union-attr]

        # Populate live state -> verify real HA states, derived directional powers, dynamic packs
        _populate_live_state(coordinator)
        await hass.async_block_till_done()

        assert hass.states.get("binary_sensor.anker_x1_ble_telemetry_available").state == STATE_ON  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_battery_level").state == "82.5"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_solar_power").state == "2400.0"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_battery_power").state == "900"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_battery_charge_power").state == "900"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_battery_discharge_power").state == "0"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_grid_import_power").state == "0"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_grid_export_power").state == "400"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_inverter_ac_voltage").state == "231.4"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_wi_fi_ssid").state == "InverterWiFi"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_grid_profile").state == "EN50549_1_IRL"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_configured_country").state == "Ireland"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_manual_backup_schedule").state == "Available"  # type: ignore[union-attr]

        # Dynamic battery pack entities discovered with translated placeholders
        assert hass.states.get("sensor.anker_x1_ble_battery_1234_voltage").state == "448.2"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_battery_1234_current_raw").state == "2.05"  # type: ignore[union-attr]

        # Enabling a disabled raw diagnostic sensor promotes it into watched_fields
        assert "config_flag1" not in coordinator._watched_fields
        entity_registry.async_update_entity(flag_entry, disabled_by=None)
        await hass.async_block_till_done()
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data
        assert "config_flag1" in coordinator._watched_fields

        # Populate then simulate BLE disconnect -> honest unavailability, counters remain live!
        _populate_live_state(coordinator)
        await hass.async_block_till_done()
        coordinator.failure_count = 3
        coordinator._invalidate("Bluetooth disconnected")
        await hass.async_block_till_done()

        assert hass.states.get("binary_sensor.anker_x1_ble_telemetry_available").state == STATE_OFF  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_solar_power").state == STATE_UNAVAILABLE  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_grid_export_power").state == STATE_UNAVAILABLE  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_ble_failure_count").state == "3"  # type: ignore[union-attr]
        assert hass.states.get("sensor.anker_x1_ble_ble_sample_count").state == "10"  # type: ignore[union-attr]

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


@pytest.mark.usefixtures("mock_bluetooth_dependency")
async def test_configuration_controls_via_real_ha_services(hass: HomeAssistant) -> None:
    entry = make_config_entry()
    entry.add_to_hass(hass)

    with patch.object(X1Coordinator, "_run", new=AsyncMock()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator: X1Coordinator = entry.runtime_data
        _populate_live_state(coordinator)
        await hass.async_block_till_done()

        coordinator.async_write_settings = AsyncMock()  # type: ignore[method-assign]

        # Select (single-property)
        assert hass.states.get("select.anker_x1_ble_operating_mode").state == "Self consumption"  # type: ignore[union-attr]
        await hass.services.async_call(
            "select",
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: "select.anker_x1_ble_operating_mode", ATTR_OPTION: "Time of use"},
            blocking=True,
        )
        coordinator.async_write_settings.assert_awaited_with(
            {"shift_mode": (FIELDS["shift_mode"].prop, 1)}
        )

        # Coupled select: Country and grid profile
        assert (
            hass.states.get("select.anker_x1_ble_country_and_grid_profile").state  # type: ignore[union-attr]
            == "Ireland / EN50549_1_IRL"
        )
        await hass.services.async_call(
            "select",
            SERVICE_SELECT_OPTION,
            {
                ATTR_ENTITY_ID: "select.anker_x1_ble_country_and_grid_profile",
                ATTR_OPTION: "Germany / VDE-AR-N 4105",
            },
            blocking=True,
        )
        coordinator.async_write_settings.assert_awaited_with(
            {
                "region_spec": (FIELDS["region_spec"].prop, 1),
                "country": (FIELDS["country"].prop, 1),
                "grid_profile": (FIELDS["grid_profile"].prop, 3),
            }
        )

        # Coupled select: Timezone writes both IANA name and POSIX rule
        assert hass.states.get("select.anker_x1_ble_timezone").state == "Europe/Dublin"  # type: ignore[union-attr]
        await hass.services.async_call(
            "select",
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: "select.anker_x1_ble_timezone", ATTR_OPTION: "Europe/Berlin"},
            blocking=True,
        )
        tz_written = coordinator.async_write_settings.await_args.args[0]
        assert tz_written["time_zone_setting"][1] == b"Europe/Berlin"
        assert b"CET" in tz_written["posix"][1]

        # Number (scaled 0.1% step)
        assert hass.states.get("number.anker_x1_ble_software_export_limit").state == "75.5"  # type: ignore[union-attr]
        await hass.services.async_call(
            "number",
            SERVICE_SET_VALUE,
            {ATTR_ENTITY_ID: "number.anker_x1_ble_software_export_limit", ATTR_VALUE: 50.5},
            blocking=True,
        )
        coordinator.async_write_settings.assert_awaited_with(
            {
                "software_power_export_limit_input": (
                    FIELDS["software_power_export_limit_input"].prop,
                    505,
                )
            }
        )

        # Switch
        assert hass.states.get("switch.anker_x1_ble_allow_grid_charging").state == STATE_ON  # type: ignore[union-attr]
        await hass.services.async_call(
            "switch",
            SERVICE_TURN_OFF,
            {ATTR_ENTITY_ID: "switch.anker_x1_ble_allow_grid_charging"},
            blocking=True,
        )
        coordinator.async_write_settings.assert_awaited_with(
            {"grid_charging": (FIELDS["grid_charging"].prop, 0)}
        )
        await hass.services.async_call(
            "switch",
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.anker_x1_ble_allow_grid_charging"},
            blocking=True,
        )
        coordinator.async_write_settings.assert_awaited_with(
            {"grid_charging": (FIELDS["grid_charging"].prop, 1)}
        )

        # Text (IPv4)
        assert hass.states.get("text.anker_x1_ble_modbus_ip").state == "192.168.1.50"  # type: ignore[union-attr]
        await hass.services.async_call(
            "text",
            TEXT_SET_VALUE,
            {ATTR_ENTITY_ID: "text.anker_x1_ble_modbus_ip", ATTR_VALUE: "10.0.0.5"},
            blocking=True,
        )
        coordinator.async_write_settings.assert_awaited_with(
            {"modbus_i_p": (FIELDS["modbus_i_p"].prop, 0x0A000005)}
        )

        # Non-EU hardware region refuses EU grid profile writes
        now = datetime.now(UTC)
        mono = time.monotonic()
        coordinator._fields["region_spec"] = FieldSample(2, now, mono)
        coordinator._publish_state()
        await hass.async_block_till_done()
        assert (
            hass.states.get("select.anker_x1_ble_country_and_grid_profile").state  # type: ignore[union-attr]
            == STATE_UNAVAILABLE
        )

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


def test_control_codecs_field_decoders_grid_profiles_and_timezones() -> None:
    assert len(CONTROLS) == 23

    # Text IPv4 codec validation
    ip_ctrl = CONTROL_MAP["modbus_i_p"]
    assert ip_ctrl.encode(" 192.168.1.10 ") == 0xC0A8010A
    assert ip_ctrl.decode("192.168.1.10") == "192.168.1.10"
    assert ip_ctrl.decode("not-an-ip") is None
    assert ip_ctrl.decode(123) is None
    with pytest.raises(ValueError, match="IPv4"):
        ip_ctrl.encode(12345)

    # Switch codec validation
    sw_ctrl = CONTROL_MAP["grid_charging"]
    assert sw_ctrl.encode(True) == 1 and sw_ctrl.decode(1) is True
    assert sw_ctrl.decode(2) is None
    with pytest.raises(ValueError, match="on or off"):
        sw_ctrl.encode(1)

    # Select codec validation
    sel_ctrl = CONTROL_MAP["shift_mode"]
    assert sel_ctrl.encode("Smart") == 20 and sel_ctrl.decode(20) == "Smart"
    assert sel_ctrl.decode(99) is None
    with pytest.raises(ValueError, match="Unsupported"):
        sel_ctrl.encode("Unknown")

    # Number codec validation
    num_ctrl = CONTROL_MAP["software_power_export_limit_input"]
    assert num_ctrl.encode(12.5) == 125 and num_ctrl.decode(125) == 12.5
    assert num_ctrl.decode(True) is None
    assert num_ctrl.decode(9999) is None
    for bad in (True, "50", float("nan"), -1, 101, 12.34):
        with pytest.raises(ValueError):
            num_ctrl.encode(bad)

    # Field decoders
    assert (
        FIELDS["manual_backup_power"].decode(PropertyValue(Property(0xF00C, 0), b'{"a":1}\x00'))
        == '{"a":1}'
    )
    assert (
        FIELDS["modbus_i_p"].decode(PropertyValue(Property(0x0057, 3), b"\x01\x02\x00\xc0"))
        == "192.0.2.1"
    )
    with pytest.raises(Exception, match="Invalid"):
        FIELDS["battery_reserve"].decode(
            PropertyValue(Property(0x0001, 2), (105).to_bytes(2, "little"))
        )
    with pytest.raises(Exception, match="Invalid"):
        FIELDS["manual_backup_power"].decode(PropertyValue(Property(0xF00C, 0), b"{bad json"))

    # Grid profiles
    assert len(GRID_PROFILES) == 22
    assert country_name(None) is None
    assert country_name(20) == "Ireland"
    assert profile_info(None) == (None, None)
    assert profile_info(999) == (None, None)
    assert profile_info(22) == ("EN50549_1_IRL", "Ireland")
    # Profile 3 is shared by Germany (1), Ukraine (19), Hungary (24)
    assert profile_info(3) == ("VDE-AR-N 4105", None)
    assert profile_info(3, 19) == ("VDE-AR-N 4105", "Ukraine")

    # Timezones
    names = timezone_names()
    assert "UTC" in names and "localtime" not in names
    settings = timezone_settings("Europe/Dublin")
    assert settings["time_zone_setting"][1] == b"Europe/Dublin"
    with pytest.raises(ValueError, match="Unknown"):
        timezone_settings("Mars/Olympus")
    with (
        patch("custom_components.anker_solix_local.timezone.TZPATH", ()),
        patch(
            "custom_components.anker_solix_local.timezone.files",
            side_effect=ModuleNotFoundError("no tzdata"),
        ),
        pytest.raises(ValueError, match="unavailable"),
    ):
        timezone_settings("UTC")
    with (
        patch("custom_components.anker_solix_local.timezone.TZPATH", ()),
        patch("custom_components.anker_solix_local.timezone.files") as mock_files,
    ):
        mock_files.return_value.joinpath.return_value.read_bytes.return_value = b"TZif2no-newline"
        with pytest.raises(ValueError, match="footer"):
            timezone_settings("UTC")


async def test_configuration_select_validation_errors(hass: HomeAssistant) -> None:
    from custom_components.anker_solix_local.select import X1ConfigurationSelect

    entry = make_config_entry()
    entry.add_to_hass(hass)
    coordinator = X1Coordinator(hass, entry)
    coordinator.hass = hass
    _populate_live_state(coordinator)

    gp_select = X1ConfigurationSelect(coordinator, "grid_profile", list(GRID_PROFILES))
    gp_select.hass = hass
    with pytest.raises(ServiceValidationError, match="Unsupported"):
        await gp_select.async_select_option("Not/Real")

    # Wrong region raises ServiceValidationError
    now = datetime.now(UTC)
    mono = time.monotonic()
    coordinator._fields["region_spec"] = FieldSample(99, now, mono)
    coordinator._publish_state()
    with pytest.raises(ServiceValidationError, match="different hardware region"):
        await gp_select.async_select_option("Germany / VDE-AR-N 4105")

    tz_select = X1ConfigurationSelect(coordinator, "time_zone_setting", ["UTC", "Bad/Zone"])
    tz_select.hass = hass
    with pytest.raises(ServiceValidationError, match="Unknown"):
        await tz_select.async_select_option("Bad/Zone")

    # Single-property control rejects invalid input with ServiceValidationError
    from custom_components.anker_solix_local.text import X1Text

    text_entity = X1Text(coordinator, CONTROL_MAP["modbus_i_p"])
    with pytest.raises(ServiceValidationError):
        await text_entity.async_set_value("999.999.999.999")
