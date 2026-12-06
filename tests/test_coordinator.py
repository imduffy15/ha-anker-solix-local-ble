"""Tests for X1Coordinator lifecycle, tiered polling, watchdog, serialization, and errors."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
import struct
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import UpdateFailed
import pytest

from custom_components.anker_solix_local.ble.errors import AuthenticationError, ProtocolError
from custom_components.anker_solix_local.ble.properties import Property, PropertyValue
from custom_components.anker_solix_local.ble.readings import (
    BATTERY_PROPERTY,
    OTHER_READING_PROPERTIES,
)
from custom_components.anker_solix_local.ble.voltage import ElectricalReadings, PackElectrical
from custom_components.anker_solix_local.ble.wifi import WifiNetwork, WifiStatus
from custom_components.anker_solix_local.const import STALE_SECONDS
from custom_components.anker_solix_local.coordinator import FieldSample, X1Coordinator
from custom_components.anker_solix_local.fields import FIELDS
from tests.conftest import make_config_entry


def _make_reading_props() -> tuple[PropertyValue, list[PropertyValue]]:
    battery = PropertyValue(BATTERY_PROPERTY, (320).to_bytes(2, "little", signed=True))
    others: list[PropertyValue] = []
    for prop in OTHER_READING_PROPERTIES:
        if prop.code == 0x0005:
            raw = (750).to_bytes(2, "little")
        elif prop.data_type == 5:
            raw = struct.pack("<f", 1000.0)
        else:
            raw = (100).to_bytes(4, "little")
        others.append(PropertyValue(prop, raw))
    return battery, others


async def test_watchdog_and_monotonic_freshness_helpers(hass: HomeAssistant) -> None:
    entry = make_config_entry()
    entry.add_to_hass(hass)
    coordinator = X1Coordinator(hass, entry)
    coordinator.running = True
    coordinator.last_update_success = True
    coordinator.client = SimpleNamespace(connected=True)  # type: ignore[assignment]

    # Before first sample, watchdog does nothing
    coordinator._watchdog(None)
    assert coordinator.last_update_success is True

    # Fresh sample stays valid
    coordinator.sample_monotonic = time.monotonic()
    coordinator._watchdog(None)
    assert coordinator.last_update_success is True

    # Stale sample invalidates
    coordinator.sample_monotonic = time.monotonic() - STALE_SECONDS - 1
    coordinator._watchdog(None)
    assert coordinator.last_update_success is False
    assert coordinator.last_error == "Battery sample is stale"

    # Disconnected client invalidates immediately
    coordinator.last_update_success = True
    coordinator.sample_monotonic = time.monotonic()
    coordinator.client = SimpleNamespace(connected=False)  # type: ignore[assignment]
    coordinator._watchdog(None)
    assert coordinator.last_update_success is False
    assert coordinator.last_error == "Bluetooth disconnected"

    # Monotonic freshness helpers
    now = datetime.now(UTC)
    mono = time.monotonic()
    coordinator._fields["grid_profile"] = FieldSample(22, now, mono)
    coordinator._electrical = ElectricalReadings(inverter_ac_voltage=230.0)
    coordinator._electrical_monotonic = mono
    coordinator._wifi_ssid = "HomeWiFi"
    coordinator._wifi_monotonic = mono
    coordinator._publish_state(mark_success=True)

    assert coordinator.field_fresh("grid_profile") is True
    assert coordinator.electrical_fresh() is True
    assert coordinator.wifi_fresh() is True

    # Refresh no-ops keep state untouched
    assert await coordinator._async_update_data() is coordinator.data
    await coordinator.async_refresh()
    await coordinator.async_request_refresh()

    # Expired monotonic timestamps mark fields stale
    coordinator._fields["grid_profile"] = FieldSample(22, now, mono - 1000)
    coordinator._electrical_monotonic = mono - STALE_SECONDS - 1
    coordinator._wifi_monotonic = mono - 1000
    coordinator._publish_state()
    assert coordinator.field_fresh("grid_profile") is False
    assert coordinator.electrical_fresh() is False
    assert coordinator.wifi_fresh() is False


async def test_device_selection_pinned_and_automatic_and_connection_warning(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    weak = SimpleNamespace(
        scanner=SimpleNamespace(source="0c:8b:95:00:00:02"),
        advertisement=SimpleNamespace(rssi=-75),
        ble_device="gl-s10-dev",
    )
    strong = SimpleNamespace(
        scanner=SimpleNamespace(source="AA:BB:CC:DD:EE:FF"),
        advertisement=SimpleNamespace(rssi=-55),
        ble_device="strong-dev",
    )

    # Automatic picks strongest RSSI
    entry_auto = make_config_entry(proxy_source="")
    entry_auto.add_to_hass(hass)
    coord_auto = X1Coordinator(hass, entry_auto)
    with patch(
        "custom_components.anker_solix_local.coordinator.bluetooth.async_scanner_devices_by_address",
        return_value=[weak, strong],
    ):
        assert coord_auto._device() == "strong-dev"
        assert coord_auto.source == "AA:BB:CC:DD:EE:FF"
        assert coord_auto.rssi == -55

    with (
        patch(
            "custom_components.anker_solix_local.coordinator.bluetooth.async_scanner_devices_by_address",
            return_value=[],
        ),
        pytest.raises(UpdateFailed, match="any connectable"),
    ):
        coord_auto._device()

    # Pinned matches case-insensitively and never falls back
    entry_pin = make_config_entry(proxy_source="0C:8B:95:00:00:02")
    entry_pin.add_to_hass(hass)
    coord_pin = X1Coordinator(hass, entry_pin)
    with patch(
        "custom_components.anker_solix_local.coordinator.bluetooth.async_scanner_devices_by_address",
        return_value=[weak, strong],
    ):
        assert coord_pin._device() == "gl-s10-dev"
        assert coord_pin.source == "0c:8b:95:00:00:02"

    with (
        patch(
            "custom_components.anker_solix_local.coordinator.bluetooth.async_scanner_devices_by_address",
            return_value=[strong],
        ),
        pytest.raises(UpdateFailed, match="configured Bluetooth proxy"),
    ):
        coord_pin._device()

    # Warns if habluetooth did not enforce pinning
    fake_client = SimpleNamespace(pin_enforced=False)
    caplog.set_level(logging.WARNING)
    with (
        patch(
            "custom_components.anker_solix_local.coordinator.bluetooth.async_scanner_devices_by_address",
            return_value=[weak],
        ),
        patch(
            "custom_components.anker_solix_local.coordinator.establish_connection",
            AsyncMock(return_value=fake_client),
        ),
    ):
        got = await coord_pin._connection(None, lambda _c: None)
        assert got is fake_client
    assert "Bluetooth proxy pin was not applied" in caplog.text


async def test_control_serialization_read_vs_write_errors_and_settings(
    hass: HomeAssistant,
) -> None:
    entry = make_config_entry()
    entry.add_to_hass(hass)
    coordinator = X1Coordinator(hass, entry)
    coordinator.running = True
    coordinator.last_update_success = True

    # Disconnected raises immediately
    with pytest.raises(HomeAssistantError, match="disconnected"):
        await coordinator.async_control(AsyncMock())

    # Connected client: read vs write error messages never leak payloads
    fake_client = SimpleNamespace(
        connected=True,
        scan_wifi=AsyncMock(side_effect=RuntimeError("SECRET_SCAN_PAYLOAD")),
        configure_wifi=AsyncMock(side_effect=RuntimeError("SECRET_WIFI_PASSWORD")),
        set_verified_settings=AsyncMock(),
    )
    coordinator.client = fake_client  # type: ignore[assignment]

    with pytest.raises(HomeAssistantError) as read_err:
        await coordinator.async_scan_wifi()
    assert "read action failed" in str(read_err.value)
    assert "SECRET_SCAN_PAYLOAD" not in str(read_err.value)

    with pytest.raises(HomeAssistantError) as write_err:
        await coordinator.async_configure_wifi("MyNet", "SecretPass")
    assert "Outcome may be unknown" in str(write_err.value)
    assert "SECRET_WIFI_PASSWORD" not in str(write_err.value)

    # Successful scan_wifi & configure_wifi
    fake_client.scan_wifi = AsyncMock(return_value=[WifiNetwork("NetA", -50, 3, 4)])
    assert await coordinator.async_scan_wifi() == [
        {"ssid": "NetA", "rssi": -50, "authentication": 3, "encryption": 4}
    ]
    fake_client.configure_wifi = AsyncMock(return_value=WifiStatus(credentials_accepted=True))
    coordinator.next_wifi_read = 999999.0
    await coordinator.async_configure_wifi("MyNet", "SecretPass")
    assert coordinator.next_wifi_read == 0.0

    # Successful async_write_settings updates unified fields (including grid_profile)
    gp_prop = FIELDS["grid_profile"].prop
    res_prop = FIELDS["battery_reserve"].prop
    fake_client.set_verified_settings = AsyncMock(
        return_value=[PropertyValue(gp_prop, b"\x16"), PropertyValue(res_prop, b"\x19\x00")]
    )
    await coordinator.async_write_settings(
        {"grid_profile": (gp_prop, 22), "battery_reserve": (res_prop, 25)}
    )
    assert coordinator.data.fields["grid_profile"].value == 22
    assert coordinator.data.fields["battery_reserve"].value == 25

    # Failed write clears affected fields and schedules immediate re-read
    fake_client.set_verified_settings = AsyncMock(side_effect=ProtocolError("readback mismatch"))
    with pytest.raises(HomeAssistantError, match="Outcome may be unknown"):
        await coordinator.async_write_settings({"grid_profile": (gp_prop, 4)})
    assert coordinator.data.fields["grid_profile"].value is None
    assert coordinator.field_due["grid_profile"] == 0.0

    # Lock serializes concurrent controls
    order: list[str] = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_op(_c: object) -> str:
        order.append("first-start")
        started.set()
        await release.wait()
        order.append("first-end")
        return "first"

    async def second_op(_c: object) -> str:
        order.append("second")
        return "second"

    t1 = asyncio.create_task(coordinator.async_control(slow_op))
    await started.wait()
    assert coordinator.control_busy is True
    t2 = asyncio.create_task(coordinator.async_control(second_op))
    await asyncio.sleep(0.01)
    assert order == ["first-start"]
    release.set()
    assert await asyncio.gather(t1, t2) == ["first", "second"]
    assert order == ["first-start", "first-end", "second"]
    assert coordinator.control_busy is False


async def test_priority_tiered_field_polling_and_watch_promotion(hass: HomeAssistant) -> None:
    entry = make_config_entry()
    entry.add_to_hass(hass)
    coordinator = X1Coordinator(hass, entry)

    read_codes: list[tuple[int, int]] = []

    async def fake_read(prop: Property) -> PropertyValue:
        read_codes.append((prop.code, prop.mode or 0))
        if prop.data_type == 0:
            return PropertyValue(prop, b"{}" if prop.code == 0xF00C else b"UTC")
        size = {1: 1, 2: 2, 3: 4}[prop.data_type]
        return PropertyValue(prop, bytes(size))

    coordinator.client = SimpleNamespace(connected=True, read_property=fake_read)  # type: ignore[assignment]

    # Mark all priority fields not due so only a watched disabled field is promoted
    future = time.monotonic() + 1000
    for key in list(coordinator.field_due):
        if coordinator._is_priority_field(key):
            coordinator.field_due[key] = future
        else:
            coordinator.field_due[key] = 0.0

    # Promote a disabled raw field via watch_field -> it gets read FIRST!
    coordinator.watch_field("config_flag1")
    assert coordinator._is_priority_field("config_flag1") is True
    ran = await coordinator._read_fields(time.monotonic())
    assert ran is True
    assert read_codes[0] == (FIELDS["config_flag1"].code, FIELDS["config_flag1"].mode)

    coordinator.unwatch_field("config_flag1")
    assert coordinator._is_priority_field("config_flag1") is False

    # Failed property read marks sample None and backs off
    coordinator.field_due["system_status"] = 0.0
    coordinator.client = SimpleNamespace(
        connected=True, read_property=AsyncMock(side_effect=ProtocolError("bad"))
    )  # type: ignore[assignment]
    await coordinator._read_fields(time.monotonic())
    assert coordinator._fields["system_status"].value is None
    assert coordinator.field_due["system_status"] > time.monotonic()


async def test_run_loop_recovery_auth_reauth_and_error_backoff(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    entry = make_config_entry()
    entry.add_to_hass(hass)
    coordinator = X1Coordinator(hass, entry)
    battery_prop, other_props = _make_reading_props()

    class _FakeClient:
        attempt = 0

        def __init__(self, *_a, **_kw) -> None:
            self.connected = False

        async def connect(self) -> None:
            _FakeClient.attempt += 1
            if _FakeClient.attempt == 1:
                raise AuthenticationError("rejected")
            if _FakeClient.attempt == 2:
                raise RuntimeError("transient-ble-drop")
            self.connected = True

        async def disconnect(self) -> None:
            self.connected = False

        async def read_property(self, prop: Property) -> PropertyValue:
            if prop == BATTERY_PROPERTY:
                return battery_prop
            if prop.data_type == 0:
                return PropertyValue(prop, b"{}" if prop.code == 0xF00C else b"UTC")
            size = {1: 1, 2: 2, 3: 4}[prop.data_type]
            return PropertyValue(prop, bytes(size))

        async def read_properties(self, _props) -> list[PropertyValue]:
            return other_props

        async def read_voltages(self) -> ElectricalReadings:
            return ElectricalReadings(
                inverter_ac_voltage=231.0,
                packs=(PackElectrical("PACK0001", 448.0, 0.5),),
            )

        async def get_wifi_status(self) -> WifiStatus:
            return WifiStatus(ssid="SolarWiFi")

    sleeps: list[float] = []
    real_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)
        await real_sleep(0)
        if len(sleeps) >= 3:
            coordinator.running = False

    caplog.set_level(logging.INFO)
    with (
        patch("custom_components.anker_solix_local.coordinator.SolixClient", _FakeClient),
        patch("custom_components.anker_solix_local.coordinator.asyncio.sleep", fake_sleep),
        patch.object(entry, "async_start_reauth") as mock_reauth,
    ):
        coordinator.start()
        first_task = coordinator.task
        coordinator.start()  # idempotent while running
        assert coordinator.task is first_task
        assert first_task is not None
        await first_task
        await coordinator.stop()

    # Attempt 1: auth failure triggered reauth once; Attempt 2: transient failure;
    # Attempt 3: connected, polled core + electrical + fields + Wi-Fi, logged recovery!
    mock_reauth.assert_called_once_with(hass)
    assert coordinator.connection_count == 1
    assert coordinator.sample_count == 1
    assert coordinator.failure_count == 2
    assert coordinator.last_update_success is True
    assert coordinator.data.readings is not None
    assert coordinator.data.readings.soc_percent == 75.0
    assert coordinator.data.electrical is not None
    assert coordinator.data.electrical.inverter_ac_voltage == 231.0
    assert coordinator.data.wifi_ssid == "SolarWiFi"
    assert "telemetry restored" in caplog.text


async def test_secondary_read_failures_and_stop_cancels_inflight_controls(
    hass: HomeAssistant,
) -> None:
    entry = make_config_entry()
    entry.add_to_hass(hass)
    coordinator = X1Coordinator(hass, entry)
    coordinator.running = True
    coordinator.last_update_success = True
    coordinator.client = SimpleNamespace(
        connected=True,
        read_voltages=AsyncMock(side_effect=ProtocolError("bad voltage")),
        get_wifi_status=AsyncMock(side_effect=ProtocolError("bad wifi")),
        disconnect=AsyncMock(side_effect=RuntimeError("disconnect fail")),
    )  # type: ignore[assignment]

    await coordinator._read_voltages()
    assert coordinator._electrical is None
    assert coordinator._electrical_monotonic is None

    await coordinator._read_wifi()
    assert coordinator._wifi_ssid is None
    assert coordinator._wifi_monotonic is None

    # In-flight control task is cancelled cleanly by coordinator.stop()
    started = asyncio.Event()
    gate = asyncio.Event()

    async def hung_control(_client: object) -> None:
        started.set()
        await gate.wait()

    control_task = asyncio.create_task(coordinator.async_control(hung_control))
    await started.wait()
    await coordinator.stop()
    with pytest.raises(asyncio.CancelledError):
        await control_task
    await coordinator._disconnect()
    assert coordinator.client is None
