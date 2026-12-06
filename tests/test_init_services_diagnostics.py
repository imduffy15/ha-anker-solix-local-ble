"""Tests for integration setup/unload, services, and HA diagnostics redaction."""

from __future__ import annotations

from datetime import UTC, datetime
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.exceptions import ServiceValidationError
import pytest

from custom_components.anker_solix_local import (
    DOMAIN,
    async_setup,
    async_setup_entry,
    async_unload_entry,
)
from custom_components.anker_solix_local.ble.errors import ProtocolError
from custom_components.anker_solix_local.ble.properties import Property, PropertyValue
from custom_components.anker_solix_local.ble.wifi import WifiNetwork
from custom_components.anker_solix_local.diagnostics import (
    async_get_config_entry_diagnostics,
    decode_field,
    display_field,
)
from custom_components.anker_solix_local.services import (
    SERVICE_SCAN_WIFI,
    async_register_services,
)
from tests.conftest import make_fake_entry


async def test_setup_and_unload_lifecycle() -> None:
    registered: dict[tuple[str, str], object] = {}
    hass = SimpleNamespace(
        services=SimpleNamespace(
            has_service=lambda d, s: (d, s) in registered,
            async_register=lambda d, s, fn, **_kw: registered.__setitem__((d, s), fn),
        ),
        config_entries=SimpleNamespace(
            async_forward_entry_setups=AsyncMock(return_value=True),
            async_unload_platforms=AsyncMock(return_value=True),
            async_reload=AsyncMock(),
        ),
    )
    entry = make_fake_entry()
    entry.async_on_unload = MagicMock()
    entry.add_update_listener = MagicMock(return_value=lambda: None)

    assert await async_setup(hass, {}) is True  # type: ignore[arg-type]
    assert (DOMAIN, SERVICE_SCAN_WIFI) in registered

    fake_coord = SimpleNamespace(start=MagicMock(), stop=AsyncMock())
    with patch("custom_components.anker_solix_local.X1Coordinator", return_value=fake_coord):
        assert await async_setup_entry(hass, entry) is True  # type: ignore[arg-type]
        assert entry.runtime_data is fake_coord
        fake_coord.start.assert_called_once()
        assert await async_unload_entry(hass, entry) is True  # type: ignore[arg-type]
        fake_coord.stop.assert_awaited_once()


async def test_scan_wifi_service_resolution_and_validation() -> None:
    handlers = {}
    entries = {}
    hass = SimpleNamespace(
        services=SimpleNamespace(
            has_service=lambda d, s: (d, s) in handlers,
            async_register=lambda d, s, fn, **_kw: handlers.__setitem__((d, s), fn),
        ),
        config_entries=SimpleNamespace(
            async_get_entry=lambda eid: entries.get(eid),
            async_entries=lambda _d: list(entries.values()),
        ),
    )
    async_register_services(hass)  # type: ignore[arg-type]
    # Idempotent second call
    async_register_services(hass)  # type: ignore[arg-type]
    scan = handlers[(DOMAIN, SERVICE_SCAN_WIFI)]

    # 0 entries -> ServiceValidationError
    with pytest.raises(ServiceValidationError, match="No loaded"):
        await scan(SimpleNamespace(data={}))

    # 1 loaded entry -> works with omitted entry_id or explicit entry_id
    e1 = make_fake_entry(entry_id="e1")
    fake_client = SimpleNamespace(
        scan_wifi=AsyncMock(return_value=[WifiNetwork("SolarAP", -58, 3, 4)])
    )

    async def _run_control(op, **_kw):
        return await op(fake_client)

    e1.runtime_data = SimpleNamespace(
        running=True,
        async_control=AsyncMock(side_effect=_run_control),
    )
    entries["e1"] = e1
    res = await scan(SimpleNamespace(data={}))
    assert res == {
        "networks": [{"ssid": "SolarAP", "rssi": -58, "authentication": 3, "encryption": 4}]
    }
    res2 = await scan(SimpleNamespace(data={"entry_id": "e1"}))
    assert res2 == res

    # Invalid explicit entry_id -> ServiceValidationError
    with pytest.raises(ServiceValidationError, match="Select a loaded"):
        await scan(SimpleNamespace(data={"entry_id": "does-not-exist"}))

    # 2 loaded entries with omitted entry_id -> ServiceValidationError
    e2 = make_fake_entry(entry_id="e2", unique_id="30:76:F5:00:00:02")
    e2.runtime_data = SimpleNamespace(running=True, async_control=AsyncMock())
    entries["e2"] = e2
    with pytest.raises(ServiceValidationError, match="Multiple"):
        await scan(SimpleNamespace(data={}))


async def test_diagnostics_download_redacts_all_sensitive_fields() -> None:
    now = datetime.now(UTC)
    entry = make_fake_entry(
        address="30:76:F5:11:22:33",
        user_id="super-secret-owner-uid",
        proxy_source="0C:8B:95:AA:BB:CC",
        options={"battery_sign": 1},
    )

    # Unloaded entry still produces safe diagnostics
    unloaded = await async_get_config_entry_diagnostics(None, entry)  # type: ignore[arg-type]
    assert unloaded["loaded"] is False
    serialized_unloaded = json.dumps(unloaded)
    assert "super-secret-owner-uid" not in serialized_unloaded
    assert "30:76:F5:11:22:33" not in serialized_unloaded

    # Loaded entry redacts user_id, MACs, Wi-Fi SSID, Modbus IP, and battery pack serials
    entry.runtime_data = SimpleNamespace(
        running=True,
        client=SimpleNamespace(connected=True),
        last_update_success=True,
        _proxy_source=lambda: "0C:8B:95:AA:BB:CC",
        source="0C:8B:95:AA:BB:CC",
        rssi=-68,
        sample_count=42,
        connection_count=2,
        failure_count=1,
        connected_since=now,
        last_error=None,
        last_error_at=None,
        sample_monotonic=None,
        control_busy=False,
        data={
            "soc_percent": 75.5,
            "wifi_ssid": "MyPrivateHomeSSID",
            "pack_ak7secret00001_voltage": 448.0,
            "pack_ak7secret00001_current_raw": 1.25,
            "battery_sample_time": now,
            "diagnostics": {
                "shift_mode": {"value": 1, "read_at": now},
                "modbus_i_p": {"value": "192.168.1.50", "read_at": now},
            },
        },
    )
    diag = await async_get_config_entry_diagnostics(None, entry)  # type: ignore[arg-type]
    serialized = json.dumps(diag)
    for secret in (
        "super-secret-owner-uid",
        "30:76:F5:11:22:33",
        "0C:8B:95:AA:BB:CC",
        "MyPrivateHomeSSID",
        "ak7secret00001",
        "192.168.1.50",
    ):
        assert secret not in serialized, f"Leaked secret in diagnostics: {secret}"
    assert diag["loaded"] is True
    assert diag["readings"]["soc_percent"] == 75.5
    assert diag["readings"]["pack_1_voltage"] == 448.0
    assert diag["diagnostics_fields"]["shift_mode"]["display"] == "Time Of Use"


def test_decode_and_display_field_helpers() -> None:
    assert (
        decode_field("battery_reserve", PropertyValue(Property(1, 2), (20).to_bytes(2, "little")))
        == 20
    )
    assert (
        decode_field("modbus_i_p", PropertyValue(Property(87, 3), b"\x01\x02\x00\xc0"))
        == "192.0.2.1"
    )
    assert decode_field("manual_backup_power", PropertyValue(Property(61452, 0), b"{}\x00")) == "{}"
    with pytest.raises(json.JSONDecodeError):
        decode_field("manual_backup_power", PropertyValue(Property(61452, 0), b"{not-json"))
    with pytest.raises(ProtocolError):
        decode_field("battery_reserve", PropertyValue(Property(1, 2), (101).to_bytes(2, "little")))

    assert display_field("shift_mode", 1) == "Time Of Use"
    assert display_field("shift_mode", 255) == "Unknown mode (255)"
    assert display_field("grid_charging", 1) == "On"
    assert display_field("grid_charging", 2) == "Unknown (2)"
    assert display_field("country", 20) == "Ireland"
    assert display_field("country", 999) == "Country code 999"
    assert display_field("modbus_choose", 1) == "TCP"
    assert display_field("modbus_choose", 9) == "Unknown mode (9)"
    assert display_field("manual_backup_power", "x" * 300) == "Available"
