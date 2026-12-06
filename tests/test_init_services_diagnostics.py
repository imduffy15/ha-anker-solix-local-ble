"""Real Home Assistant integration setup, unload, services, and diagnostics tests."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
import pytest

from custom_components.anker_solix_local.ble.readings import Readings
from custom_components.anker_solix_local.ble.voltage import ElectricalReadings, PackElectrical
from custom_components.anker_solix_local.const import DOMAIN
from custom_components.anker_solix_local.coordinator import FieldSample, X1Coordinator
from custom_components.anker_solix_local.diagnostics import (
    async_get_config_entry_diagnostics,
    display_field,
)
from custom_components.anker_solix_local.services import SERVICE_SCAN_WIFI
from tests.conftest import TEST_ADDRESS, TEST_USER_ID, make_config_entry


@pytest.mark.usefixtures("mock_bluetooth_dependency")
async def test_setup_unload_and_scan_wifi_service(hass: HomeAssistant) -> None:
    entry = make_config_entry()
    entry.add_to_hass(hass)

    with patch.object(X1Coordinator, "_run", new=AsyncMock()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        assert hass.services.has_service(DOMAIN, SERVICE_SCAN_WIFI)

        coordinator: X1Coordinator = entry.runtime_data
        coordinator.async_scan_wifi = AsyncMock(  # type: ignore[method-assign]
            return_value=[{"ssid": "HomeWiFi", "rssi": -58, "authentication": 3, "encryption": 4}]
        )

        # Single loaded entry needs no entry_id
        response = await hass.services.async_call(
            DOMAIN,
            SERVICE_SCAN_WIFI,
            {},
            blocking=True,
            return_response=True,
        )
        assert response == {
            "networks": [{"ssid": "HomeWiFi", "rssi": -58, "authentication": 3, "encryption": 4}]
        }

        # Explicit entry_id works; unknown entry_id fails validation
        response2 = await hass.services.async_call(
            DOMAIN,
            SERVICE_SCAN_WIFI,
            {"entry_id": entry.entry_id},
            blocking=True,
            return_response=True,
        )
        assert response2 == response

        with pytest.raises(ServiceValidationError, match="Select a loaded"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_SCAN_WIFI,
                {"entry_id": "nonexistent"},
                blocking=True,
                return_response=True,
            )

        # Second loaded entry requires explicit entry_id
        entry2 = make_config_entry(
            entry_id="entry-2",
            unique_id="30:76:F5:00:00:02",
            address="30:76:F5:00:00:02",
        )
        entry2.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry2.entry_id)
        await hass.async_block_till_done()

        with pytest.raises(ServiceValidationError, match="Multiple"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_SCAN_WIFI,
                {},
                blocking=True,
                return_response=True,
            )

        # Unload both entries cleanly
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_unload(entry2.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.NOT_LOADED
        assert not coordinator.running

        # Calling scan_wifi when no entry is loaded raises ServiceValidationError
        with pytest.raises(ServiceValidationError, match="No loaded"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_SCAN_WIFI,
                {},
                blocking=True,
                return_response=True,
            )


@pytest.mark.usefixtures("mock_bluetooth_dependency")
async def test_diagnostics_download_redacts_all_sensitive_fields(hass: HomeAssistant) -> None:
    entry = make_config_entry(
        address="30:76:F5:AA:BB:CC",
        unique_id="30:76:F5:AA:BB:CC",
        user_id="secret-owner-uid-999",
        proxy_source="0C:8B:95:11:22:33",
    )
    entry.add_to_hass(hass)

    # Before loading, diagnostics still returns safely redacted metadata
    unloaded = await async_get_config_entry_diagnostics(hass, entry)
    assert unloaded["loaded"] is False
    assert "secret-owner-uid-999" not in json.dumps(unloaded)
    assert "30:76:F5:AA:BB:CC" not in json.dumps(unloaded)

    with patch.object(X1Coordinator, "_run", new=AsyncMock()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        coordinator: X1Coordinator = entry.runtime_data
        now = datetime.now(UTC)
        mono = time.monotonic()
        coordinator.client = SimpleNamespace(connected=True)  # type: ignore[assignment]
        coordinator.source = "0C:8B:95:11:22:33"
        coordinator.rssi = -64
        coordinator.sample_monotonic = mono
        coordinator.sample_count = 42
        coordinator.connection_count = 2
        coordinator.failure_count = 1
        coordinator.connected_since = now
        coordinator._readings = Readings(
            soc_percent=80.0,
            solar_power_w=1500.0,
            battery_power_w=500,
            solar_to_load_power=1000,
            solar_to_battery_power=500,
            solar_to_grid_power=0,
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
        coordinator._electrical = ElectricalReadings(
            inverter_ac_voltage=231.5,
            packs=(PackElectrical("SECRETBATSERIAL1", 448.0, 1.25),),
        )
        coordinator._electrical_read_at = now
        coordinator._electrical_monotonic = mono
        coordinator._wifi_ssid = "MyPrivateHomeWiFi"
        coordinator._wifi_read_at = now
        coordinator._wifi_monotonic = mono
        coordinator._fields = {
            "modbus_i_p": FieldSample("192.168.10.50", now, mono),
            "shift_mode": FieldSample(0, now, mono),
            "grid_charging": FieldSample(1, now, mono),
            "country": FieldSample(20, now, mono),
            "grid_profile": FieldSample(22, now, mono),
            "modbus_choose": FieldSample(1, now, mono),
            "manual_backup_power": FieldSample("x" * 300, now, mono),
        }
        coordinator._publish_state(mark_success=True)

        bundle = await async_get_config_entry_diagnostics(hass, entry)
        dumped = json.dumps(bundle)
        for secret in (
            "secret-owner-uid-999",
            "30:76:F5:AA:BB:CC",
            "0C:8B:95:11:22:33",
            "MyPrivateHomeWiFi",
            "192.168.10.50",
            "SECRETBATSERIAL1",
        ):
            assert secret not in dumped, f"Diagnostics leaked {secret}"

        assert bundle["loaded"] is True
        assert bundle["connection"]["proxy_pinned"] is True
        assert bundle["readings"]["battery_charge_power"] == 500
        assert bundle["electrical"]["packs"] == [
            {"pack": "pack_1", "voltage_v": 448.0, "current_raw_a": 1.25}
        ]
        assert bundle["fields"]["shift_mode"]["display"] == "Self Consumption"
        assert bundle["fields"]["grid_charging"]["display"] == "On"
        assert bundle["fields"]["country"]["display"] == "Ireland"
        assert bundle["fields"]["grid_profile"]["display"] == "EN50549_1_IRL"
        assert bundle["fields"]["modbus_choose"]["display"] == "TCP"
        assert bundle["fields"]["manual_backup_power"]["display"] == "Available"

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


def test_display_field_unknown_and_none_values() -> None:
    assert display_field("shift_mode", None) is None
    assert display_field("shift_mode", 99) == "Unknown mode (99)"
    assert display_field("modbus_choose", 99) == "Unknown mode (99)"
    assert display_field("grid_charging", 9) == "Unknown (9)"
    assert display_field("country", 999) == "Country code 999"
    assert display_field("grid_profile", 999) == "Unknown profile (999)"
    assert TEST_ADDRESS and TEST_USER_ID
