"""One authenticated connection, bounded reads and explicit sample freshness."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
import logging
import time
from typing import Any

import bleak_retry_connector
from bleak_retry_connector import establish_connection
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .ble import AuthenticationError, SolixClient
from .ble.properties import Property
from .ble.readings import READING_PROPERTIES, readings_from_properties
from .ble.voltage import ELECTRICAL_KEYS
from .const import (
    AUTH_BACKOFF_SECONDS,
    CONF_ADDRESS,
    CONF_PROXY_SOURCE,
    CONF_USER_ID,
    DEFAULT_DEVICE_NAME,
    DOMAIN,
    MANUFACTURER,
    MODEL,
    POLL_SECONDS,
    PROFILE_POLL_SECONDS,
    STALE_SECONDS,
    WIFI_POLL_SECONDS,
)
from .diagnostics import FIELD_DEFINITIONS, decode_field
from .pinned import pinned_client_class

_LOGGER = logging.getLogger(__name__)
GRID_PROFILE = Property(0x0A0C, 1, 2)


def build_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Build consistent DeviceInfo shared across all entity platforms."""
    identifier = entry.unique_id or entry.entry_id
    address = entry.data.get(CONF_ADDRESS, "") if hasattr(entry, "data") else ""
    connections: set[tuple[str, str]] = set()
    if isinstance(address, str) and address:
        connections.add((dr.CONNECTION_BLUETOOTH, dr.format_mac(address)))
    return DeviceInfo(
        identifiers={(DOMAIN, identifier)},
        connections=connections,
        name=DEFAULT_DEVICE_NAME,
        manufacturer=MANUFACTURER,
        model=MODEL,
    )


class X1Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Manage one persistent authenticated BLE session with bounded polling."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DEFAULT_DEVICE_NAME, config_entry=entry)
        self.entry = entry
        self.data: dict[str, Any] = {}
        self.last_update_success = False
        self.client: SolixClient | None = None
        self.task: asyncio.Task[None] | None = None
        self.running = False
        self.sample_monotonic: float | None = None
        self.sample_count = 0
        self.connection_count = 0
        self.failure_count = 0
        self.source: str | None = None
        self.rssi: int | None = None
        self.connected_since: datetime | None = None
        self.last_error: str | None = None
        self.last_error_at: datetime | None = None
        self._unavailable_logged = False
        self._reauth_triggered = False
        self.cancel_watchdog: Callable[[], None] | None = None
        self.profile_data: dict[str, Any] = {}
        self.voltage_data: dict[str, Any] = {}
        self.next_profile_read: float = 0
        self.wifi_data: dict[str, Any] = {}
        self.next_wifi_read: float = 0
        self.field_data: dict[str, dict[str, Any]] = {}
        self.field_due: dict[str, float] = {row[0]: 0 for row in FIELD_DEFINITIONS}
        self.io_lock = asyncio.Lock()
        self.control_busy = False
        self.control_tasks: set[asyncio.Task[Any]] = set()

    def _proxy_source(self) -> str:
        raw = self.entry.options.get(CONF_PROXY_SOURCE, self.entry.data.get(CONF_PROXY_SOURCE, ""))
        return str(raw).strip()

    def _device(self) -> Any:
        address = self.entry.data[CONF_ADDRESS]
        source = self._proxy_source()
        target_source = source.upper()
        candidates = list(
            bluetooth.async_scanner_devices_by_address(self.hass, address, connectable=True)
        )
        if target_source:
            for candidate in candidates:
                if str(candidate.scanner.source).strip().upper() == target_source:
                    self.source = candidate.scanner.source
                    self.rssi = candidate.advertisement.rssi
                    return candidate.ble_device
            raise UpdateFailed("X1 is not visible through the configured Bluetooth proxy")
        if candidates:
            best = max(
                candidates,
                key=lambda item: (
                    item.advertisement.rssi if item.advertisement.rssi is not None else -999
                ),
            )
            self.source = best.scanner.source
            self.rssi = best.advertisement.rssi
            return best.ble_device
        raise UpdateFailed("X1 is not visible through any connectable Bluetooth proxy")

    async def _connection(self, _device: Any, disconnected_callback: Callable[[Any], None]) -> Any:
        def disconnected(client: Any) -> None:
            disconnected_callback(client)
            self.hass.loop.call_soon_threadsafe(self._watchdog, None)

        source = self._proxy_source()
        client = await establish_connection(
            pinned_client_class(source)
            if source
            else bleak_retry_connector.BleakClientWithServiceCache,
            self._device(),
            DEFAULT_DEVICE_NAME,
            disconnected_callback=disconnected,
            max_attempts=1,
            ble_device_callback=self._device,
            timeout=30,
        )
        if source and not getattr(client, "pin_enforced", False):
            _LOGGER.warning("Bluetooth proxy pin was not applied; Home Assistant chose the path")
        return client

    def _invalidate(self, reason: str) -> None:
        if self.running and self.last_update_success:
            self.last_error = reason
            self.last_error_at = datetime.now(UTC)
            self.async_set_update_error(UpdateFailed(reason))

    def _publish_partial(self, updates: dict[str, Any]) -> None:
        """Merge secondary data without falsely flipping availability back to True."""
        merged = {**self.data, **updates}
        if self.last_update_success:
            self.async_set_updated_data(merged)
        else:
            self.data = merged
            self.async_update_listeners()

    @callback
    def _watchdog(self, _now: Any) -> None:
        if self.sample_monotonic is None:
            return
        if not self.client or not self.client.connected:
            self._invalidate("Bluetooth disconnected")
        elif time.monotonic() - self.sample_monotonic >= STALE_SECONDS:
            self._invalidate("Battery sample is stale")

    async def async_request_refresh(self) -> None:
        """The continuous five-second loop owns reads; never refresh cached data."""

    async def async_refresh(self) -> None:
        """Prevent generic coordinator refreshes from validating cached data."""

    def start(self) -> None:
        self.running = True
        self.cancel_watchdog = async_track_time_interval(
            self.hass, self._watchdog, timedelta(seconds=1)
        )
        self.task = self.hass.async_create_background_task(self._run(), "Anker X1 BLE telemetry")

    async def stop(self) -> None:
        self.running = False
        for task in tuple(self.control_tasks):
            task.cancel()
        if self.control_tasks:
            await asyncio.gather(*tuple(self.control_tasks), return_exceptions=True)
        if self.cancel_watchdog:
            self.cancel_watchdog()
            self.cancel_watchdog = None
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None

    async def async_control(
        self, operation: Callable[[SolixClient], Awaitable[Any]], *, timeout: float = 45
    ) -> Any:
        """Serialize user actions with polling and lifecycle; never retry writes."""
        task = asyncio.current_task()
        if task is not None:
            self.control_tasks.add(task)
        try:
            async with asyncio.timeout(timeout), self.io_lock:
                if not self.running or not self.client or not self.client.connected:
                    raise HomeAssistantError("Inverter Bluetooth is disconnected")
                self.control_busy = True
                self.async_update_listeners()
                try:
                    return await operation(self.client)
                finally:
                    self.control_busy = False
                    self.async_update_listeners()
                    self._watchdog(None)
        except asyncio.CancelledError:
            raise
        except HomeAssistantError:
            raise
        except Exception as exc:
            # No payload or credentials in exception messages. Writes may have
            # reached the device, including when acknowledgement was lost.
            raise HomeAssistantError(
                f"Bluetooth action failed ({type(exc).__name__}). Outcome may be unknown; "
                "check refreshed settings before retrying."
            ) from None
        finally:
            if task is not None:
                self.control_tasks.discard(task)

    async def async_write_settings(self, settings: dict[str, tuple[Property, int | bytes]]) -> None:
        async def write(client: SolixClient) -> None:
            try:
                values = await client.set_verified_settings(list(settings.values()))
                now = datetime.now(UTC)
                for key, value in zip(settings, values, strict=True):
                    if key == "grid_profile":
                        self.profile_data = {
                            "grid_profile_code": value.as_int(),
                            "grid_profile_read_at": now,
                        }
                    else:
                        self.field_data[key] = {
                            "value": decode_field(key, value),
                            "read_at": now,
                        }
                        self.field_due[key] = time.monotonic() + 60
                self._publish_partial({**self.profile_data, "diagnostics": dict(self.field_data)})
            except BaseException:
                for key in settings:
                    if key == "grid_profile":
                        self.profile_data = {
                            "grid_profile_code": None,
                            "grid_profile_read_at": None,
                        }
                        self.next_profile_read = 0
                    else:
                        self.field_data[key] = {"value": None, "read_at": None}
                        self.field_due[key] = 0
                self._publish_partial({**self.profile_data, "diagnostics": dict(self.field_data)})
                raise

        await self.async_control(write)

    async def _disconnect(self) -> None:
        self.connected_since = None
        if self.client:
            try:
                async with asyncio.timeout(10):
                    await self.client.disconnect()
            except Exception:
                _LOGGER.debug("BLE cleanup did not complete")
            finally:
                self.client = None

    async def _read_voltages(self) -> None:
        """Optional measurement failures do not replace valid battery readings."""
        assert self.client is not None
        try:
            async with asyncio.timeout(6):
                values = await self.client.read_voltages()
                self.voltage_data = {**dict.fromkeys(self.voltage_data), **values}
            self.voltage_data["voltage_sample_time"] = datetime.now(UTC)
        except Exception as exc:
            self.voltage_data = {
                **dict.fromkeys(set(ELECTRICAL_KEYS) | set(self.voltage_data)),
                "voltage_sample_time": None,
            }
            _LOGGER.debug("Voltage read unavailable (%s)", type(exc).__name__)
        self._publish_partial(self.voltage_data)
        self._watchdog(None)

    async def _read_wifi(self) -> None:
        assert self.client is not None
        self.next_wifi_read = time.monotonic() + WIFI_POLL_SECONDS
        try:
            async with asyncio.timeout(3):
                wifi = await self.client.get_wifi_status()
            self.wifi_data = {"wifi_ssid": wifi.ssid, "wifi_read_at": datetime.now(UTC)}
        except Exception as exc:
            self.wifi_data = {"wifi_ssid": None, "wifi_read_at": None}
            _LOGGER.debug("Wi-Fi information unavailable (%s)", type(exc).__name__)
        self._publish_partial(self.wifi_data)
        self._watchdog(None)

    async def _read_diagnostics(self) -> None:
        """Three due fields per loop; fast battery reads retain priority."""
        assert self.client is not None
        now = time.monotonic()
        due = sorted(
            (row for row in FIELD_DEFINITIONS if self.field_due[row[0]] <= now),
            key=lambda row: (row[5], self.field_due[row[0]]),
        )[:3]
        for key, _label, code, kind, mode, interval in due:
            self.field_due[key] = now + interval
            try:
                async with asyncio.timeout(2):
                    value = await self.client.read_property(Property(code, kind, mode))
                self.field_data[key] = {
                    "value": decode_field(key, value),
                    "read_at": datetime.now(UTC),
                }
            except Exception as exc:
                self.field_data[key] = {"value": None, "read_at": None}
                self.field_due[key] = now + 300
                _LOGGER.debug("Diagnostic %s unavailable (%s)", key, type(exc).__name__)
            if not self.client.connected:
                break
        self._publish_partial({"diagnostics": dict(self.field_data)})
        self._watchdog(None)

    async def _read_grid_profile(self) -> None:
        """Read a setting without letting its absence hide power measurements."""
        assert self.client is not None
        self.next_profile_read = time.monotonic() + PROFILE_POLL_SECONDS
        try:
            async with asyncio.timeout(6):
                value = await self.client.read_property(GRID_PROFILE)
            self.profile_data = {
                "grid_profile_code": value.as_int(),
                "grid_profile_read_at": datetime.now(UTC),
            }
        except Exception as exc:
            self.profile_data = {"grid_profile_code": None, "grid_profile_read_at": None}
            _LOGGER.debug("Grid profile read unavailable (%s)", type(exc).__name__)
        self._publish_partial(self.profile_data)
        self._watchdog(None)

    async def _run(self) -> None:
        backoff = POLL_SECONDS
        battery_prop = next(p for p in READING_PROPERTIES if p.code == 0x3A)
        other_props = [p for p in READING_PROPERTIES if p != battery_prop]
        try:
            while self.running:
                started = time.monotonic()
                try:
                    async with self.io_lock:
                        if not self.client or not self.client.connected:
                            await self._disconnect()
                            self.client = SolixClient(
                                self.entry.data[CONF_ADDRESS],
                                user_id=self.entry.data[CONF_USER_ID],
                                connection_factory=self._connection,
                                timeout=5,
                            )
                            async with asyncio.timeout(45):
                                await self.client.connect()
                            self.connection_count += 1
                            self.connected_since = datetime.now(UTC)
                            self.profile_data = {}
                            self.voltage_data = {}
                            self.next_profile_read = 0
                            self.wifi_data = {}
                            self.next_wifi_read = 0
                            self.field_data = {}
                            self.field_due = {row[0]: 0 for row in FIELD_DEFINITIONS}
                        # Timestamp precisely when the battery reply arrives, not after
                        # authentication, another field, or cached/unsolicited traffic.
                        async with asyncio.timeout(8):
                            battery = await self.client.read_property(battery_prop)
                            received_at = datetime.now(UTC)
                            received_monotonic = time.monotonic()
                            properties = [battery, *await self.client.read_properties(other_props)]
                        readings = readings_from_properties(properties)
                        if readings.battery_power_w is None:
                            raise UpdateFailed("Missing battery measurement")
                        self.sample_monotonic = received_monotonic
                        self.sample_count += 1
                        if self._unavailable_logged:
                            _LOGGER.info(
                                "Anker X1 BLE telemetry restored via %s (RSSI %s dBm)",
                                self.source or "unknown proxy",
                                self.rssi,
                            )
                            self._unavailable_logged = False
                        self._reauth_triggered = False
                        self.last_error = None
                        self.async_set_updated_data(
                            {
                                **asdict(readings),
                                **self.profile_data,
                                **self.voltage_data,
                                **self.wifi_data,
                                "rssi_at_connect": self.rssi,
                                "diagnostics": dict(self.field_data),
                                "battery_sample_time": received_at,
                                "sample_count": self.sample_count,
                                "connection_count": self.connection_count,
                                "failure_count": self.failure_count,
                                "read_duration_s": round(time.monotonic() - received_monotonic, 3),
                            }
                        )
                        await self._read_voltages()
                        if (
                            self.client.connected
                            and time.monotonic() - received_monotonic < 8
                            and time.monotonic() >= self.next_profile_read
                        ):
                            await self._read_grid_profile()
                        if self.client.connected and time.monotonic() - received_monotonic < 8:
                            await self._read_diagnostics()
                        if (
                            self.client.connected
                            and time.monotonic() - received_monotonic < 8
                            and time.monotonic() >= self.next_wifi_read
                        ):
                            await self._read_wifi()
                    backoff = POLL_SECONDS
                    await asyncio.sleep(max(0, POLL_SECONDS - (time.monotonic() - started)))
                except asyncio.CancelledError:
                    raise
                except AuthenticationError:
                    self.failure_count += 1
                    self.last_error = "AuthenticationError"
                    self.last_error_at = datetime.now(UTC)
                    self.async_set_update_error(
                        UpdateFailed("Inverter rejected the configured owner account ID")
                    )
                    if not self._reauth_triggered:
                        _LOGGER.error(
                            "Anker X1 rejected the configured owner account ID; "
                            "reauthentication is required"
                        )
                        self._reauth_triggered = True
                        self._unavailable_logged = True
                        if hasattr(self.entry, "async_start_reauth"):
                            self.entry.async_start_reauth(self.hass)
                    else:
                        _LOGGER.debug(
                            "Anker X1 authentication still failing; retry in %ss",
                            AUTH_BACKOFF_SECONDS,
                        )
                    async with self.io_lock:
                        await self._disconnect()
                    await asyncio.sleep(AUTH_BACKOFF_SECONDS)
                except Exception as exc:
                    self.failure_count += 1
                    exc_name = type(exc).__name__
                    self.last_error = exc_name
                    self.last_error_at = datetime.now(UTC)
                    # Exception text may contain addresses/backend details. Never log
                    # authentication data or protocol payloads.
                    self.async_set_update_error(UpdateFailed(f"BLE read failed ({exc_name})"))
                    if not self._unavailable_logged:
                        _LOGGER.warning(
                            "X1 telemetry unavailable (%s); retry in %ss", exc_name, backoff
                        )
                        self._unavailable_logged = True
                    else:
                        _LOGGER.debug(
                            "X1 telemetry still unavailable (%s); retry in %ss",
                            exc_name,
                            backoff,
                        )
                    async with self.io_lock:
                        await self._disconnect()
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 60)
        finally:
            await self._disconnect()
