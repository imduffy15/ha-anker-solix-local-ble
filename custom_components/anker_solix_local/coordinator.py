"""One authenticated connection, bounded reads and explicit sample freshness."""
import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import logging
import time

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from datetime import timedelta

from .ble import SolixClient
from .ble.properties import Property
from .ble.voltage import ELECTRICAL_KEYS
from .diagnostics import FIELD_DEFINITIONS, decode_field
from .ble.readings import READING_PROPERTIES, readings_from_properties
from .pinned import pinned_client_class

_LOGGER = logging.getLogger(__name__)
DOMAIN = "anker_solix_local"
POLL_SECONDS = 5
STALE_SECONDS = 20
PROFILE_POLL_SECONDS = 60
GRID_PROFILE = Property(0x0A0C, 1, 2)

class X1Coordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name="Anker X1 BLE", config_entry=entry)
        self.entry = entry
        self.data = {}
        self.last_update_success = False
        self.client = None
        self.task = None
        self.running = False
        self.sample_monotonic = None
        self.sample_count = 0
        self.connection_count = 0
        self.failure_count = 0
        self.source = None
        self.rssi = None
        self.cancel_watchdog = None
        self.profile_data = {}
        self.voltage_data = {}
        self.next_profile_read = 0
        self.wifi_data = {}
        self.next_wifi_read = 0
        self.field_data = {}
        self.field_due = {row[0]: 0 for row in FIELD_DEFINITIONS}
        self.io_lock = asyncio.Lock()
        self.control_busy = False
        self.control_tasks = set()

    def _proxy_source(self):
        return self.entry.options.get("proxy_source", self.entry.data.get("proxy_source", ""))

    def _device(self):
        address = self.entry.data["address"]
        source = self._proxy_source()
        candidates = bluetooth.async_scanner_devices_by_address(self.hass, address, connectable=True)
        for candidate in candidates:
            if not source or candidate.scanner.source == source:
                self.source = candidate.scanner.source
                self.rssi = candidate.advertisement.rssi
                return candidate.ble_device
        raise UpdateFailed("X1 is not visible through the configured Bluetooth proxy")

    async def _connection(self, _device, disconnected_callback):
        def disconnected(client):
            disconnected_callback(client)
            self.hass.loop.call_soon_threadsafe(self._watchdog, None)
        source = self._proxy_source()
        client = await establish_connection(
            pinned_client_class(source) if source else BleakClientWithServiceCache,
            self._device(), "Anker X1 BLE",
            disconnected_callback=disconnected, max_attempts=1,
            ble_device_callback=self._device, timeout=30,
        )
        if source and not client.pin_enforced:
            _LOGGER.warning("Bluetooth proxy pin was not applied; Home Assistant chose the path")
        return client

    def _invalidate(self, reason):
        if self.running and self.last_update_success:
            self.async_set_update_error(UpdateFailed(reason))

    @callback
    def _watchdog(self, _now):
        if self.sample_monotonic is None:
            return
        if not self.client or not self.client.connected:
            self._invalidate("Bluetooth disconnected")
        elif time.monotonic() - self.sample_monotonic >= STALE_SECONDS:
            self._invalidate("Battery sample is stale")

    async def async_request_refresh(self):
        """The continuous five-second loop owns reads; never refresh cached data."""

    async def async_refresh(self):
        """Prevent generic coordinator refreshes from validating cached data."""

    def start(self):
        self.running = True
        self.cancel_watchdog = async_track_time_interval(self.hass, self._watchdog, timedelta(seconds=1))
        self.task = self.hass.async_create_background_task(self._run(), "Anker X1 BLE telemetry")

    async def stop(self):
        self.running = False
        for task in tuple(self.control_tasks):
            task.cancel()
        if self.control_tasks:
            await asyncio.gather(*tuple(self.control_tasks), return_exceptions=True)
        if self.cancel_watchdog:
            self.cancel_watchdog()
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass

    async def async_control(self, operation, *, timeout=45):
        """Serialize user actions with polling and lifecycle; never retry writes."""
        task = asyncio.current_task()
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
            self.control_tasks.discard(task)

    async def async_write_settings(self, settings):
        async def write(client):
            try:
                values = await client.set_verified_settings(list(settings.values()))
                now = datetime.now(timezone.utc)
                for key, value in zip(settings, values, strict=True):
                    if key == "grid_profile":
                        self.profile_data = {"grid_profile_code": value.as_int(), "grid_profile_read_at": now}
                    else:
                        self.field_data[key] = {"value": decode_field(key, value), "read_at": now}
                        self.field_due[key] = time.monotonic() + 60
                self.async_set_updated_data({**self.data, **self.profile_data, "diagnostics": dict(self.field_data)})
            except BaseException:
                for key in settings:
                    if key == "grid_profile":
                        self.profile_data = {"grid_profile_code": None, "grid_profile_read_at": None}
                        self.next_profile_read = 0
                    else:
                        self.field_data[key] = {"value": None, "read_at": None}
                        self.field_due[key] = 0
                self.async_set_updated_data({**self.data, **self.profile_data, "diagnostics": dict(self.field_data)})
                raise
        await self.async_control(write)

    async def _disconnect(self):
        if self.client:
            try:
                async with asyncio.timeout(10):
                    await self.client.disconnect()
            except Exception:
                _LOGGER.debug("BLE cleanup did not complete")
            finally:
                self.client = None

    async def _read_voltages(self):
        """Optional measurement failures do not replace valid battery readings."""
        try:
            async with asyncio.timeout(6):
                values = await self.client.read_voltages()
                self.voltage_data = {**dict.fromkeys(self.voltage_data), **values}
            self.voltage_data["voltage_sample_time"] = datetime.now(timezone.utc)
        except Exception as exc:
            self.voltage_data = {**dict.fromkeys(set(ELECTRICAL_KEYS) | set(self.voltage_data)), "voltage_sample_time": None}
            _LOGGER.debug("Voltage read unavailable (%s)", type(exc).__name__)
        self.async_set_updated_data({**self.data, **self.voltage_data})
        self._watchdog(None)

    async def _read_wifi(self):
        self.next_wifi_read = time.monotonic() + 300
        try:
            async with asyncio.timeout(3):
                wifi = await self.client.get_wifi_status()
            self.wifi_data = {"wifi_ssid": wifi.ssid, "wifi_read_at": datetime.now(timezone.utc)}
        except Exception as exc:
            self.wifi_data = {"wifi_ssid": None, "wifi_read_at": None}
            _LOGGER.debug("Wi-Fi information unavailable (%s)", type(exc).__name__)
        self.async_set_updated_data({**self.data, **self.wifi_data})
        self._watchdog(None)

    async def _read_diagnostics(self):
        """Three due fields per loop; fast battery reads retain priority."""
        now = time.monotonic()
        due = sorted((row for row in FIELD_DEFINITIONS if self.field_due[row[0]] <= now),
                     key=lambda row: (row[5], self.field_due[row[0]]))[:3]
        for key, _label, code, kind, mode, interval in due:
            self.field_due[key] = now + interval
            try:
                async with asyncio.timeout(2):
                    value = await self.client.read_property(Property(code, kind, mode))
                self.field_data[key] = {
                    "value": decode_field(key, value),
                    "read_at": datetime.now(timezone.utc),
                }
            except Exception as exc:
                self.field_data[key] = {"value": None, "read_at": None}
                self.field_due[key] = now + 300
                _LOGGER.debug("Diagnostic %s unavailable (%s)", key, type(exc).__name__)
            if not self.client.connected:
                break
        self.async_set_updated_data({**self.data, "diagnostics": dict(self.field_data)})
        self._watchdog(None)

    async def _read_grid_profile(self):
        """Read a setting without letting its absence hide power measurements."""
        self.next_profile_read = time.monotonic() + PROFILE_POLL_SECONDS
        try:
            async with asyncio.timeout(6):
                value = await self.client.read_property(GRID_PROFILE)
            self.profile_data = {
                "grid_profile_code": value.as_int(),
                "grid_profile_read_at": datetime.now(timezone.utc),
            }
        except Exception as exc:
            self.profile_data = {"grid_profile_code": None, "grid_profile_read_at": None}
            _LOGGER.debug("Grid profile read unavailable (%s)", type(exc).__name__)
        self.async_set_updated_data({**self.data, **self.profile_data})
        self._watchdog(None)

    async def _run(self):
        backoff = 5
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
                                self.entry.data["address"], user_id=self.entry.data["user_id"],
                                connection_factory=self._connection, timeout=5,
                            )
                            async with asyncio.timeout(45):
                                await self.client.connect()
                            self.connection_count += 1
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
                            received_at = datetime.now(timezone.utc)
                            received_monotonic = time.monotonic()
                            properties = [battery] + await self.client.read_properties(other_props)
                        readings = readings_from_properties(properties)
                        if readings.battery_power_w is None:
                            raise UpdateFailed("Missing battery measurement")
                        self.sample_monotonic = received_monotonic
                        self.sample_count += 1
                        self.async_set_updated_data({
                            **asdict(readings), **self.profile_data, **self.voltage_data, **self.wifi_data, "rssi_at_connect": self.rssi, "diagnostics": self.field_data, "battery_sample_time": received_at,
                            "sample_count": self.sample_count,
                            "connection_count": self.connection_count,
                            "failure_count": self.failure_count,
                            "read_duration_s": round(time.monotonic() - received_monotonic, 3),
                        })
                        await self._read_voltages()
                        if self.client.connected and time.monotonic() - received_monotonic < 8 and time.monotonic() >= self.next_profile_read:
                            await self._read_grid_profile()
                        if self.client.connected and time.monotonic() - received_monotonic < 8:
                            await self._read_diagnostics()
                        if self.client.connected and time.monotonic() - received_monotonic < 8 and time.monotonic() >= self.next_wifi_read:
                            await self._read_wifi()
                    backoff = 5
                    await asyncio.sleep(max(0, POLL_SECONDS - (time.monotonic() - started)))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.failure_count += 1
                    # Exception text may contain addresses/backend details. Never log
                    # authentication data or protocol payloads.
                    self.async_set_update_error(UpdateFailed(f"BLE read failed ({type(exc).__name__})"))
                    _LOGGER.warning("X1 telemetry unavailable (%s); retry in %ss", type(exc).__name__, backoff)
                    async with self.io_lock:
                        await self._disconnect()
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 60)
        finally:
            await self._disconnect()
