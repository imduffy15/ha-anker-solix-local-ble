"""Tests for X1Coordinator lifecycle, polling, watchdog, serialization, and error handling."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.core import HassJob, HassJobType, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import UpdateFailed
import pytest

from custom_components.anker_solix_local.ble.errors import AuthenticationError, ProtocolError
from custom_components.anker_solix_local.ble.properties import Property, PropertyValue
from custom_components.anker_solix_local.ble.readings import READING_PROPERTIES
from custom_components.anker_solix_local.ble.wifi import WifiStatus
from custom_components.anker_solix_local.const import STALE_SECONDS
from custom_components.anker_solix_local.coordinator import GRID_PROFILE, X1Coordinator
from custom_components.anker_solix_local.diagnostics import FIELD_DEFINITIONS
from tests.conftest import make_fake_entry


def _make_coordinator(entry=None) -> X1Coordinator:
    c = object.__new__(X1Coordinator)
    c.entry = entry or make_fake_entry()  # type: ignore[assignment]
    c.config_entry = None
    c.hass = SimpleNamespace(loop=asyncio.get_running_loop())  # type: ignore[assignment]
    c.running = True
    c.last_update_success = True
    c.client = None
    c.task = None
    c.cancel_watchdog = None
    c.sample_monotonic = None
    c.sample_count = 0
    c.connection_count = 0
    c.failure_count = 0
    c.source = None
    c.rssi = None
    c.connected_since = None
    c.last_error = None
    c.last_error_at = None
    c._unavailable_logged = False
    c._reauth_triggered = False
    c.io_lock = asyncio.Lock()
    c.control_busy = False
    c.control_tasks = set()
    c.profile_data = {}
    c.voltage_data = {}
    c.next_profile_read = 0
    c.wifi_data = {}
    c.next_wifi_read = 0
    c.field_data = {}
    c.field_due = {row[0]: 0 for row in FIELD_DEFINITIONS}
    c.data = {"battery_power_w": 120}
    c.async_update_listeners = Mock()  # type: ignore[method-assign]
    c.async_set_update_error = Mock()  # type: ignore[method-assign]
    c.async_set_updated_data = lambda data: setattr(c, "data", data)  # type: ignore[method-assign]
    return c


async def test_watchdog_states_and_event_loop_scheduler(tmp_path) -> None:
    coordinator = _make_coordinator()
    coordinator.client = SimpleNamespace(connected=True)  # type: ignore[assignment]
    coordinator.sample_monotonic = None
    coordinator._watchdog(None)
    coordinator.async_set_update_error.assert_not_called()

    coordinator.sample_monotonic = time.monotonic()
    coordinator._watchdog(None)
    coordinator.async_set_update_error.assert_not_called()

    coordinator.sample_monotonic = time.monotonic() - STALE_SECONDS - 1
    coordinator._watchdog(None)
    assert str(coordinator.async_set_update_error.call_args.args[0]) == "Battery sample is stale"
    coordinator.async_set_update_error.reset_mock()

    coordinator.client.connected = False
    coordinator._watchdog(None)
    assert str(coordinator.async_set_update_error.call_args.args[0]) == "Bluetooth disconnected"
    coordinator.async_set_update_error.reset_mock()

    coordinator.running = False
    coordinator._watchdog(None)
    coordinator.async_set_update_error.assert_not_called()

    coordinator.running = True
    coordinator.last_update_success = False
    coordinator._watchdog(None)
    coordinator.async_set_update_error.assert_not_called()

    assert HassJob(coordinator._watchdog).job_type == HassJobType.Callback

    hass = HomeAssistant(str(tmp_path))
    loop_thread = threading.get_ident()
    called = asyncio.Event()
    coordinator.last_update_success = True

    def verify_thread(_error):
        assert threading.get_ident() == loop_thread
        called.set()

    coordinator.async_set_update_error.side_effect = verify_thread
    cancel = async_track_time_interval(hass, coordinator._watchdog, timedelta(milliseconds=10))
    try:
        await asyncio.wait_for(called.wait(), 2)
    finally:
        cancel()


async def test_device_selection_case_insensitive_pin_and_automatic_best_rssi() -> None:
    cand_weak = SimpleNamespace(
        scanner=SimpleNamespace(source="aa:bb:cc:dd:ee:ff"),
        advertisement=SimpleNamespace(rssi=-92),
        ble_device="weak-dev",
    )
    cand_strong = SimpleNamespace(
        scanner=SimpleNamespace(source="hci0"),
        advertisement=SimpleNamespace(rssi=-65),
        ble_device="strong-dev",
    )

    # Automatic picks strongest RSSI
    c_auto = _make_coordinator(make_fake_entry(proxy_source=""))
    with patch(
        "custom_components.anker_solix_local.coordinator.bluetooth.async_scanner_devices_by_address",
        return_value=[cand_weak, cand_strong],
    ):
        assert c_auto._device() == "strong-dev"
        assert c_auto.source == "hci0" and c_auto.rssi == -65

    # Pinned matches case-insensitively (e.g. HCI0 vs hci0)
    c_pin = _make_coordinator(make_fake_entry(proxy_source="HCI0"))
    with patch(
        "custom_components.anker_solix_local.coordinator.bluetooth.async_scanner_devices_by_address",
        return_value=[cand_weak, cand_strong],
    ):
        assert c_pin._device() == "strong-dev"

    # Missing pinned proxy raises UpdateFailed
    c_missing = _make_coordinator(make_fake_entry(proxy_source="11:22:33:44:55:66"))
    with (
        patch(
            "custom_components.anker_solix_local.coordinator.bluetooth.async_scanner_devices_by_address",
            return_value=[cand_weak],
        ),
        pytest.raises(UpdateFailed, match="configured Bluetooth proxy"),
    ):
        c_missing._device()


async def test_control_serialization_redaction_and_write_invalidation() -> None:
    c = _make_coordinator()
    c._watchdog = Mock()  # type: ignore[method-assign]
    c.client = SimpleNamespace(  # type: ignore[assignment]
        connected=True,
        set_verified_settings=AsyncMock(
            side_effect=lambda items: [PropertyValue(p, p.encode_value(v)) for p, v in items]
        ),
    )

    # Serialization with io_lock
    await c.io_lock.acquire()
    op = AsyncMock(return_value=123)
    pending = asyncio.create_task(c.async_control(op))
    await asyncio.sleep(0)
    op.assert_not_called()
    c.io_lock.release()
    assert await pending == 123 and not c.control_busy

    # Failed write invalidates affected setting and redacts exception details
    reserve = Property(1, 2)
    c.client.set_verified_settings.side_effect = TimeoutError("DO_NOT_LEAK")
    with pytest.raises(HomeAssistantError) as exc_info:
        await c.async_write_settings({"battery_reserve": (reserve, 22)})
    assert "DO_NOT_LEAK" not in str(exc_info.value) and "unknown" in str(exc_info.value)
    assert c.field_data["battery_reserve"] == {"value": None, "read_at": None}
    assert c.field_due["battery_reserve"] == 0
    assert not c.control_tasks and not c.control_busy

    # Disconnected client rejects control without invoking operation
    c.client.connected = False
    op.reset_mock()
    with pytest.raises(HomeAssistantError, match="disconnected"):
        await c.async_control(op)
    op.assert_not_called()


async def test_secondary_reads_isolate_failures_and_propagate_cancellation() -> None:
    c = _make_coordinator()
    c._watchdog = Mock()  # type: ignore[method-assign]
    c.client = SimpleNamespace(  # type: ignore[assignment]
        connected=True,
        read_property=AsyncMock(return_value=PropertyValue(GRID_PROFILE, b"\x16")),
        read_voltages=AsyncMock(return_value={"inverter_ac_voltage": 230.0}),
        get_wifi_status=AsyncMock(return_value=WifiStatus(ssid="SolarNet")),
    )

    await c._read_grid_profile()
    assert c.profile_data["grid_profile_code"] == 22
    await c._read_voltages()
    assert c.voltage_data["inverter_ac_voltage"] == 230.0
    await c._read_wifi()
    assert c.wifi_data["wifi_ssid"] == "SolarNet"

    # Secondary failure preserves core battery power
    c.client.read_property.side_effect = ProtocolError("bad")
    await c._read_grid_profile()
    assert c.profile_data["grid_profile_code"] is None and c.data["battery_power_w"] == 120

    c.client.read_voltages.side_effect = ProtocolError("bad")
    await c._read_voltages()
    assert c.voltage_data["voltage_sample_time"] is None and c.data["battery_power_w"] == 120

    c.client.get_wifi_status.side_effect = ProtocolError("bad")
    await c._read_wifi()
    assert c.wifi_data["wifi_ssid"] is None and c.data["battery_power_w"] == 120

    # Cancellation is never swallowed
    c.client.read_property.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await c._read_grid_profile()


async def test_run_loop_logs_once_recovers_and_triggers_reauth_on_auth_error(caplog) -> None:
    entry = make_fake_entry()
    entry.async_start_reauth = Mock()
    c = _make_coordinator(entry)

    # First: simulate AuthenticationError triggering reauth once
    fake_auth_client = SimpleNamespace(
        connected=False,
        connect=AsyncMock(side_effect=AuthenticationError("bad uid")),
        disconnect=AsyncMock(),
    )
    sleep_calls = 0

    async def stop_after_two(_delay):
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls >= 2:
            c.running = False

    with (
        caplog.at_level(logging.INFO, logger="custom_components.anker_solix_local.coordinator"),
        patch(
            "custom_components.anker_solix_local.coordinator.SolixClient",
            return_value=fake_auth_client,
        ),
        patch(
            "custom_components.anker_solix_local.coordinator.asyncio.sleep",
            side_effect=stop_after_two,
        ),
    ):
        await c._run()

    entry.async_start_reauth.assert_called_once_with(c.hass)
    assert c.failure_count == 2
    assert c.last_error == "AuthenticationError"

    # Second: transient error logs WARNING once, then recovery logs INFO once
    c2 = _make_coordinator(make_fake_entry())
    attempt = 0

    class _FlakyClient:
        def __init__(self, *_a, **_kw):
            self.connected = False

        async def connect(self):
            nonlocal attempt
            attempt += 1
            if attempt <= 2:
                raise TimeoutError("ble timeout")
            self.connected = True

        async def disconnect(self):
            self.connected = False

        async def read_property(self, prop):
            if prop.code == 0x3A:
                return PropertyValue(prop, (250).to_bytes(2, "little", signed=True))
            raw = (
                b"ok"
                if prop.data_type == 0
                else (1).to_bytes({1: 1, 2: 2, 3: 4}[prop.data_type], "little")
            )
            return PropertyValue(prop, raw)

        async def read_properties(self, props):
            import struct

            out = []
            for p in props:
                if p.code == 0x0005:
                    out.append(PropertyValue(p, (500).to_bytes(2, "little")))
                elif p.data_type == 5:
                    out.append(PropertyValue(p, struct.pack("<f", 100.0)))
                else:
                    out.append(PropertyValue(p, (10).to_bytes(4, "little")))
            return out

        async def read_voltages(self):
            return {"inverter_ac_voltage": 230.0}

        async def get_wifi_status(self):
            return WifiStatus(ssid="MyWiFi")

    async def stop_after_recovery(_delay):
        if c2.sample_count >= 1:
            c2.running = False

    caplog.clear()
    with (
        caplog.at_level(logging.INFO, logger="custom_components.anker_solix_local.coordinator"),
        patch("custom_components.anker_solix_local.coordinator.SolixClient", _FlakyClient),
        patch(
            "custom_components.anker_solix_local.coordinator.asyncio.sleep",
            side_effect=stop_after_recovery,
        ),
    ):
        await c2._run()

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    infos = [r for r in caplog.records if r.levelno == logging.INFO]
    assert len(warnings) == 1  # Logged once across 2 consecutive failures
    assert any("restored" in r.message for r in infos)
    assert c2.sample_count == 1
    assert c2.last_error is None
    assert len(READING_PROPERTIES) >= 18


async def test_coordinator_init_start_stop_and_pin_warning(tmp_path, caplog) -> None:
    hass = HomeAssistant(str(tmp_path))
    entry = make_fake_entry(proxy_source="0C:8B:95:00:00:02")
    coord = X1Coordinator(hass, entry)  # type: ignore[arg-type]
    assert not coord.running and not coord.last_update_success
    await coord.async_request_refresh()
    await coord.async_refresh()

    # Start and cleanly stop background task + watchdog
    with patch.object(coord, "_run", AsyncMock(side_effect=asyncio.CancelledError)):
        coord.start()
        assert coord.running and coord.cancel_watchdog is not None and coord.task is not None
        await coord.stop()
        assert not coord.running and coord.cancel_watchdog is None and coord.task is None

    # Connection logs warning if habluetooth bypassed pin override
    fake_client = SimpleNamespace(pin_enforced=False)
    with (
        caplog.at_level(logging.WARNING, logger="custom_components.anker_solix_local.coordinator"),
        patch.object(coord, "_device", return_value="fake-ble-dev"),
        patch(
            "custom_components.anker_solix_local.coordinator.establish_connection",
            AsyncMock(return_value=fake_client),
        ),
    ):
        res = await coord._connection(None, Mock())
    assert res is fake_client
    assert any("proxy pin was not applied" in r.message for r in caplog.records)
