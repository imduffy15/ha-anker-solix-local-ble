"""One persistent authenticated BLE session, bounded reads, and typed state."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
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

from .ble import AuthenticationError, ElectricalReadings, Readings, SolixClient
from .ble.properties import Property
from .ble.readings import BATTERY_PROPERTY, OTHER_READING_PROPERTIES, readings_from_properties
from .const import (
    AUTH_BACKOFF_SECONDS,
    CONF_ADDRESS,
    CONF_PROXY_SOURCE,
    CONF_USER_ID,
    DEFAULT_DEVICE_NAME,
    DISABLED_FIELD_POLL_SECONDS,
    DOMAIN,
    MANUFACTURER,
    MAX_FIELDS_PER_CYCLE,
    MODEL,
    POLL_SECONDS,
    SECONDARY_BUDGET_SECONDS,
    STALE_SECONDS,
    WIFI_POLL_SECONDS,
)
from .controls import ALL_CONTROL_FIELD_KEYS
from .fields import FIELD_LIST, FIELDS
from .pinned import pinned_client_class

_LOGGER = logging.getLogger(__name__)

_BASE_PRIORITY_FIELDS: frozenset[str] = ALL_CONTROL_FIELD_KEYS | frozenset(
    item.key for item in FIELD_LIST if item.sensor_enabled
)


@dataclass(frozen=True, slots=True)
class FieldSample:
    """One timestamped field value decoded from a BLE property read."""

    value: int | str | None = None
    read_at: datetime | None = None
    read_monotonic: float | None = None


@dataclass(frozen=True, slots=True)
class X1State:
    """Immutable snapshot of telemetry, electrical, network, and diagnostic state."""

    readings: Readings | None = None
    battery_sample_at: datetime | None = None
    electrical: ElectricalReadings | None = None
    electrical_read_at: datetime | None = None
    electrical_monotonic: float | None = None
    wifi_ssid: str | None = None
    wifi_read_at: datetime | None = None
    wifi_monotonic: float | None = None
    fields: dict[str, FieldSample] = field(default_factory=dict)
    rssi_at_connect: int | None = None
    proxy_source: str | None = None
    sample_count: int = 0
    connection_count: int = 0
    failure_count: int = 0
    read_duration_s: float | None = None
    connected_since: datetime | None = None
    last_error: str | None = None
    last_error_at: datetime | None = None
    control_busy: bool = False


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
        name=entry.title or DEFAULT_DEVICE_NAME,
        manufacturer=MANUFACTURER,
        model=MODEL,
    )


class X1Coordinator(DataUpdateCoordinator[X1State]):
    """Manage one persistent authenticated BLE session with bounded polling."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=entry.title or DEFAULT_DEVICE_NAME,
            config_entry=entry,
        )
        self.entry = entry
        self.data: X1State = X1State()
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

        self._readings: Readings | None = None
        self._battery_sample_at: datetime | None = None
        self._read_duration_s: float | None = None
        self._electrical: ElectricalReadings | None = None
        self._electrical_read_at: datetime | None = None
        self._electrical_monotonic: float | None = None
        self._wifi_ssid: str | None = None
        self._wifi_read_at: datetime | None = None
        self._wifi_monotonic: float | None = None
        self.next_wifi_read: float = 0.0
        self._fields: dict[str, FieldSample] = {}
        self.field_due: dict[str, float] = {item.key: 0.0 for item in FIELD_LIST}
        self._watched_fields: set[str] = set()

        self.io_lock = asyncio.Lock()
        self.control_busy = False
        self.control_tasks: set[asyncio.Task[Any]] = set()

    def watch_field(self, key: str) -> None:
        """Promote a field enabled in Home Assistant to priority polling."""
        if key in FIELDS and key not in self._watched_fields:
            self._watched_fields.add(key)
            self.field_due[key] = 0.0

    def unwatch_field(self, key: str) -> None:
        """Remove a field from active sensor watching."""
        self._watched_fields.discard(key)

    def _is_priority_field(self, key: str) -> bool:
        return key in _BASE_PRIORITY_FIELDS or key in self._watched_fields

    def _proxy_source(self) -> str:
        raw = self.entry.options.get(CONF_PROXY_SOURCE, self.entry.data.get(CONF_PROXY_SOURCE, ""))
        return str(raw).strip()

    def _build_state(self) -> X1State:
        return X1State(
            readings=self._readings,
            battery_sample_at=self._battery_sample_at,
            electrical=self._electrical,
            electrical_read_at=self._electrical_read_at,
            electrical_monotonic=self._electrical_monotonic,
            wifi_ssid=self._wifi_ssid,
            wifi_read_at=self._wifi_read_at,
            wifi_monotonic=self._wifi_monotonic,
            fields=dict(self._fields),
            rssi_at_connect=self.rssi,
            proxy_source=self.source,
            sample_count=self.sample_count,
            connection_count=self.connection_count,
            failure_count=self.failure_count,
            read_duration_s=self._read_duration_s,
            connected_since=self.connected_since,
            last_error=self.last_error,
            last_error_at=self.last_error_at,
            control_busy=self.control_busy,
        )

    def _publish_state(self, *, mark_success: bool = False) -> None:
        """Publish an immutable state snapshot without falsely flipping availability."""
        state = self._build_state()
        if mark_success or self.last_update_success:
            self.async_set_updated_data(state)
        else:
            self.data = state
            self.async_update_listeners()

    def field_sample(self, key: str) -> FieldSample | None:
        """Return the latest FieldSample for ``key``, or None if unread."""
        return self.data.fields.get(key)

    def field_fresh(self, key: str, *, max_age: float | None = None) -> bool:
        """Return True if BLE telemetry is live and ``key`` has a fresh value."""
        if not self.last_update_success:
            return False
        sample = self.data.fields.get(key)
        if sample is None or sample.value is None or sample.read_monotonic is None:
            return False
        if max_age is None:
            interval = (
                FIELDS[key].interval
                if self._is_priority_field(key)
                else DISABLED_FIELD_POLL_SECONDS
            )
            max_age = max(90.0, interval * 2.0)
        return (time.monotonic() - sample.read_monotonic) <= max_age

    def electrical_fresh(self) -> bool:
        """Return True if PCS/battery-pack electrical readings are live and fresh."""
        mono = self.data.electrical_monotonic
        return (
            self.last_update_success
            and self.data.electrical is not None
            and mono is not None
            and (time.monotonic() - mono) < STALE_SECONDS
        )

    def wifi_fresh(self) -> bool:
        """Return True if the inverter Wi-Fi SSID reading is live and fresh."""
        mono = self.data.wifi_monotonic
        return (
            self.last_update_success
            and mono is not None
            and (time.monotonic() - mono) <= WIFI_POLL_SECONDS * 2
        )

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
            self.entry.title or DEFAULT_DEVICE_NAME,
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
            self.data = self._build_state()
            self.async_set_update_error(UpdateFailed(reason))

    @callback
    def _watchdog(self, _now: Any) -> None:
        if self.sample_monotonic is None:
            return
        if not self.client or not self.client.connected:
            self._invalidate("Bluetooth disconnected")
        elif time.monotonic() - self.sample_monotonic >= STALE_SECONDS:
            self._invalidate("Battery sample is stale")

    async def _async_update_data(self) -> X1State:
        """Return current state; the background polling loop owns BLE I/O."""
        return self.data

    async def async_request_refresh(self) -> None:
        """The continuous five-second loop owns reads; never refresh cached data."""

    async def async_refresh(self) -> None:
        """Prevent generic coordinator refreshes from validating cached data."""

    def start(self) -> None:
        """Start the 1-second freshness watchdog and persistent BLE polling task."""
        if self.running:
            return
        self.running = True
        self.cancel_watchdog = async_track_time_interval(
            self.hass, self._watchdog, timedelta(seconds=1)
        )
        self.task = self.hass.async_create_background_task(
            self._run(), f"Anker X1 BLE telemetry ({self.entry.entry_id})"
        )

    async def stop(self) -> None:
        """Stop polling, cancel in-flight control tasks, and close BLE."""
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
        self,
        operation: Callable[[SolixClient], Awaitable[Any]],
        *,
        timeout: float = 45,
        is_write: bool = True,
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
                self._publish_state()
                try:
                    return await operation(self.client)
                finally:
                    self.control_busy = False
                    self._publish_state()
                    self._watchdog(None)
        except asyncio.CancelledError:
            raise
        except HomeAssistantError:
            raise
        except Exception as exc:
            # Never include payloads or credentials in exception text.
            if is_write:
                raise HomeAssistantError(
                    f"Bluetooth action failed ({type(exc).__name__}). Outcome may be unknown; "
                    "check refreshed settings before retrying."
                ) from None
            raise HomeAssistantError(
                f"Bluetooth read action failed ({type(exc).__name__})."
            ) from None
        finally:
            if task is not None:
                self.control_tasks.discard(task)

    async def async_write_settings(self, settings: dict[str, tuple[Property, int | bytes]]) -> None:
        """Write one or more verified settings and update cached state."""

        async def write(client: SolixClient) -> None:
            try:
                values = await client.set_verified_settings(list(settings.values()))
                now = datetime.now(UTC)
                mono = time.monotonic()
                for key, value in zip(settings, values, strict=True):
                    self._fields[key] = FieldSample(
                        value=FIELDS[key].decode(value),
                        read_at=now,
                        read_monotonic=mono,
                    )
                    self.field_due[key] = mono + FIELDS[key].interval
                self._publish_state()
            except BaseException:
                for key in settings:
                    self._fields[key] = FieldSample()
                    self.field_due[key] = 0.0
                self._publish_state()
                raise

        await self.async_control(write, is_write=True)

    async def async_scan_wifi(self) -> list[dict[str, Any]]:
        """Scan nearby Wi-Fi networks from the inverter without changing Wi-Fi."""

        async def operation(client: SolixClient) -> list[dict[str, Any]]:
            return [asdict(network) for network in await client.scan_wifi()]

        result: list[dict[str, Any]] = await self.async_control(
            operation, timeout=60, is_write=False
        )
        return result

    async def async_configure_wifi(self, ssid: str, password: str) -> None:
        """Submit Wi-Fi credentials once and schedule an immediate SSID refresh."""

        async def provision(client: SolixClient) -> None:
            await client.configure_wifi(ssid, password)

        await self.async_control(provision, timeout=30, is_write=True)
        self.next_wifi_read = 0.0

    def _reset_session_caches(self) -> None:
        self._electrical = None
        self._electrical_read_at = None
        self._electrical_monotonic = None
        self._wifi_ssid = None
        self._wifi_read_at = None
        self._wifi_monotonic = None
        self.next_wifi_read = 0.0
        self._fields = {}
        self.field_due = {item.key: 0.0 for item in FIELD_LIST}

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
        """Read PCS and pack electrical channels; failures do not taint power readings."""
        assert self.client is not None
        try:
            async with asyncio.timeout(6):
                self._electrical = await self.client.read_voltages()
            self._electrical_read_at = datetime.now(UTC)
            self._electrical_monotonic = time.monotonic()
        except Exception as exc:
            self._electrical = None
            self._electrical_read_at = None
            self._electrical_monotonic = None
            _LOGGER.debug("Electrical read unavailable (%s)", type(exc).__name__)

    async def _read_wifi(self) -> None:
        assert self.client is not None
        now_mono = time.monotonic()
        self.next_wifi_read = now_mono + WIFI_POLL_SECONDS
        try:
            async with asyncio.timeout(3):
                wifi = await self.client.get_wifi_status()
            self._wifi_ssid = wifi.ssid
            self._wifi_read_at = datetime.now(UTC)
            self._wifi_monotonic = time.monotonic()
        except Exception as exc:
            self._wifi_ssid = None
            self._wifi_read_at = None
            self._wifi_monotonic = None
            _LOGGER.debug("Wi-Fi information unavailable (%s)", type(exc).__name__)

    async def _read_fields(self, cycle_started: float) -> bool:
        """Read due status/setting fields within the cycle budget; return True if any read ran."""
        assert self.client is not None
        now = time.monotonic()
        due = sorted(
            (item for item in FIELD_LIST if self.field_due[item.key] <= now),
            key=lambda item: (
                0 if self._is_priority_field(item.key) else 1,
                item.interval,
                self.field_due[item.key],
            ),
        )[:MAX_FIELDS_PER_CYCLE]
        ran = False
        for item in due:
            if ran and (time.monotonic() - cycle_started) >= SECONDARY_BUDGET_SECONDS:
                break
            ran = True
            next_interval = (
                item.interval if self._is_priority_field(item.key) else DISABLED_FIELD_POLL_SECONDS
            )
            self.field_due[item.key] = time.monotonic() + next_interval
            try:
                async with asyncio.timeout(2):
                    value = await self.client.read_property(item.prop)
                self._fields[item.key] = FieldSample(
                    value=item.decode(value),
                    read_at=datetime.now(UTC),
                    read_monotonic=time.monotonic(),
                )
            except Exception as exc:
                self._fields[item.key] = FieldSample()
                self.field_due[item.key] = time.monotonic() + max(300, next_interval)
                _LOGGER.debug("Field %s unavailable (%s)", item.key, type(exc).__name__)
            if not self.client.connected:
                break
        return ran

    async def _run(self) -> None:
        backoff = POLL_SECONDS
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
                            self._reset_session_caches()

                        # Timestamp precisely when the battery reply arrives, not after
                        # authentication, another field, or cached/unsolicited traffic.
                        async with asyncio.timeout(8):
                            battery = await self.client.read_property(BATTERY_PROPERTY)
                            received_at = datetime.now(UTC)
                            received_monotonic = time.monotonic()
                            properties = [
                                battery,
                                *await self.client.read_properties(OTHER_READING_PROPERTIES),
                            ]
                        readings = readings_from_properties(properties)
                        if readings.battery_power_w is None:
                            raise UpdateFailed("Missing battery measurement")

                        self._readings = readings
                        self._battery_sample_at = received_at
                        self._read_duration_s = round(time.monotonic() - received_monotonic, 3)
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
                        self._publish_state(mark_success=True)

                        secondary_ran = False
                        if self.client.connected:
                            await self._read_voltages()
                            secondary_ran = True
                        if (
                            self.client.connected
                            and (time.monotonic() - received_monotonic) < SECONDARY_BUDGET_SECONDS
                            and await self._read_fields(received_monotonic)
                        ):
                            secondary_ran = True
                        if (
                            self.client.connected
                            and (time.monotonic() - received_monotonic) < SECONDARY_BUDGET_SECONDS
                            and time.monotonic() >= self.next_wifi_read
                        ):
                            await self._read_wifi()
                            secondary_ran = True
                        if secondary_ran:
                            self._publish_state()
                            self._watchdog(None)

                    backoff = POLL_SECONDS
                    await asyncio.sleep(max(0.0, POLL_SECONDS - (time.monotonic() - started)))
                except asyncio.CancelledError:
                    raise
                except AuthenticationError:
                    self.failure_count += 1
                    self.last_error = "AuthenticationError"
                    self.last_error_at = datetime.now(UTC)
                    self.data = self._build_state()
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
                    self.data = self._build_state()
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
