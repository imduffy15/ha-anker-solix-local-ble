"""Async public API. Opening a client authenticates; it does not change settings."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import ipaddress
from bleak import BleakClient
from bleak.backends.device import BLEDevice

from .discovery import DiscoveredDevice, bluetooth_options
from .errors import DisconnectedError, ProtocolError, RequestTimeout
from .properties import (
    BATTERY_RESERVE,
    GRID_CHARGING,
    OPERATING_MODE,
    MODBUS_IP,
    MODBUS_MODE,
    MODBUS_PORT,
    ModbusMode,
    OperatingMode,
    Property,
    PropertyValue,
    property_payload,
    property_response,
    response_transaction,
)
from .protocol import Frame, NOTIFY_UUID, SERVICE_UUID, timestamp, tlv
from .readings import READING_PROPERTIES, Readings, readings_from_properties
from .session import Session, SessionInfo
from .transport import Transport
from .wifi import (
    WifiNetwork, WifiStatus, check_response, decode_network_report, decode_scan_page, decode_ssid,
)


@dataclass(frozen=True)
class ModbusConfig:
    mode: ModbusMode
    host: ipaddress.IPv4Address
    port: int


class SolixClient:
    """X1 secure BLE client; use ``async with`` or connect()/disconnect().

    ``user_id`` is the owner's Anker account ID, not email or device serial.
    Read and write properties using explicit schemas. No operations are retried.
    """

    def __init__(
        self,
        device: DiscoveredDevice | BLEDevice | str,
        *,
        user_id: str,
        auth_method: str = "account",
        password: str | None = None,
        adapter: str | None = None,
        timeout: float = 15,
        connect_timeout: float = 30,
        settle_seconds: float = 3.5,
        chunk_size: int = 244,
        connection_factory: Callable[..., Awaitable[BleakClient]] | None = None,
    ):
        if not 0 <= settle_seconds <= 30 or timeout <= 0 or connect_timeout <= 0:
            raise ValueError("Invalid timing configuration")
        if not 1 <= chunk_size <= 244:
            raise ValueError("Chunk size must be 1..244")
        if not 1 <= len(user_id.encode()) <= 255:
            raise ValueError("An owner account user ID is required")
        if auth_method not in ("account", "password") or (
            auth_method == "password" and not password
        ):
            raise ValueError("Invalid authentication method or missing password")
        if isinstance(device, DiscoveredDevice):
            if not device.secure_capable:
                raise ProtocolError("Legacy/unknown advertisement; secure X1 required")
            device = device.device
        self._device, self._user_id = device, user_id
        self._auth_method, self._password = auth_method, password
        self._adapter = adapter
        self._connection_factory = connection_factory
        self._timeout, self._connect_timeout = timeout, connect_timeout
        self._settle, self._chunk = settle_seconds, chunk_size
        self._ble = self._transport = self._session = None
        self._transaction = 0
        self._operation_lock = asyncio.Lock()
        self._lifecycle_lock = asyncio.Lock()
        self._wifi_status = WifiStatus()

    def _notification(self, packet: Frame) -> None:
        if packet.function != 0x0F:
            return
        if packet.opcode == 0x29:
            changes = decode_network_report(packet.payload)
            if changes:
                self._wifi_status = replace(
                    self._wifi_status, **changes, reported_at=datetime.now(timezone.utc)
                )
        elif packet.opcode == 0x824 and packet.payload:
            self._wifi_status = replace(
                self._wifi_status, connection_result=packet.payload[0],
                credentials_accepted=packet.payload[0] == 0,
            )

    @property
    def connected(self) -> bool:
        return bool(
            self._ble
            and self._ble.is_connected
            and self._transport
            and not self._transport.closed
            and self._session
            and self._session.authenticated
        )

    @property
    def session_info(self) -> SessionInfo:
        self._require_session()
        return self._session.info

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *_):
        await self.disconnect()

    def _disconnected(self, _client) -> None:
        if _client is not self._ble:
            return  # A delayed callback from a previous connection must not close a new one.
        if self._session:
            self._session.authenticated = False
        if self._transport:
            self._transport.close()

    async def connect(self) -> None:
        async with self._lifecycle_lock:
            if self.connected:
                return
            if self._ble is not None:
                await self._disconnect()
            try:
                self._wifi_status = WifiStatus()
                if self._connection_factory is None:
                    self._ble = BleakClient(
                        self._device,
                        timeout=self._connect_timeout,
                        disconnected_callback=self._disconnected,
                        **bluetooth_options(self._adapter),
                    )
                    await self._ble.connect()
                else:
                    # Integration chooses the current HA device/proxy and connection
                    # policy. It returns a fresh, already-connected Bleak client.
                    self._ble = await self._connection_factory(self._device, self._disconnected)
                    if not self._ble.is_connected:
                        raise DisconnectedError("Connection factory returned a disconnected client")
                if self._ble.services.get_service(SERVICE_UUID) is None:
                    raise ProtocolError("Anker service missing")
                self._transport = Transport(
                    self._ble, timeout=self._timeout, chunk_size=self._chunk,
                    on_notification=self._notification,
                )
                self._session = Session(self._transport, self._user_id)
                self._transaction = 0
                await self._ble.start_notify(NOTIFY_UUID, self._transport.notify)
                await asyncio.sleep(self._settle)
                await self._session.handshake()
                await self._session.authenticate(method=self._auth_method, password=self._password)
            except BaseException:
                await self._disconnect()
                raise

    async def _disconnect(self) -> None:
        ble, self._ble = self._ble, None
        if self._session:
            self._session.authenticated = False
        if self._transport:
            self._transport.close()
        try:
            if ble is not None:
                await ble.disconnect()
        finally:
            self._session = self._transport = None

    async def disconnect(self) -> None:
        async with self._lifecycle_lock:
            await self._disconnect()

    def _require_session(self) -> None:
        if not self.connected:
            raise DisconnectedError("Connect and authenticate before accessing the device")

    async def _property(self, prop: Property, value: int | bytes | None = None):
        self._require_session()
        self._transaction = (self._transaction + 1) % 256
        transaction = self._transaction
        payload = property_payload(transaction, prop, value)
        response = await self._transport.request(
            0x12,
            0x100 if value is not None else 0x101,
            payload,
            matcher=lambda p: response_transaction(p) == transaction,
        )
        return property_response(response, transaction, prop, write=value is not None)

    async def read_property(self, prop: Property) -> PropertyValue:
        """Read one property with an explicit schema and optional mode byte."""
        async with self._operation_lock:
            return await self._property(prop)

    async def read_voltages(self) -> dict[str, float | None]:
        """Read A5102 AC and MPPT voltages without changing inverter settings."""
        from .voltage import decode_voltages
        async with self._operation_lock:
            self._require_session()
            response = await self._transport.request(0x12, 0x0132, tlv(0xA1, b"\x21"))
            return decode_voltages(response)

    async def get_readings(self, *, timeout: float = 15) -> Readings:
        """Read SOC, power and generation without writing any device settings.

        Sequential property reads, not an atomic snapshot. ``timeout`` bounds
        the complete read operation; each command also uses the client timeout.
        """
        if timeout <= 0:
            raise ValueError("Readings timeout must be positive")
        try:
            async with asyncio.timeout(timeout):
                return readings_from_properties(await self.read_properties(READING_PROPERTIES))
        except TimeoutError as exc:
            raise RequestTimeout("Timed out reading X1 measurements") from exc

    async def read_properties(self, properties: Sequence[Property]) -> list[PropertyValue]:
        """Sequential reads, preserving order. Not an atomic device snapshot."""
        async with self._operation_lock:
            return [await self._property(prop) for prop in properties]

    async def write_property(
        self, prop: Property, value: int | bytes, *, verify: bool = False
    ) -> PropertyValue | None:
        """Write once, require status 6, optionally compare raw readback.

        A timeout/disconnect after transmission leaves the outcome unknown. This
        method never retries. Units/ranges/access rights belong to the schema.
        """
        raw = prop.encode_value(value)
        async with self._operation_lock:
            await self._property(prop, raw)
            if verify:
                result = await self._property(prop)
                if result.raw != raw:
                    raise ProtocolError("Write acknowledged but readback differs")
                return result
        return None

    async def get_modbus_config(self) -> ModbusConfig:
        values = await self.read_properties((MODBUS_MODE, MODBUS_IP, MODBUS_PORT))
        try:
            mode = ModbusMode(values[0].as_int())
        except ValueError as exc:
            raise ProtocolError("Unknown Modbus mode") from exc
        return ModbusConfig(mode, values[1].as_ipv4(), values[2].as_int())

    async def get_battery_reserve(self) -> int:
        """Return the backup reserve in whole percent."""
        value = (await self.read_property(BATTERY_RESERVE)).as_int()
        if not 0 <= value <= 100:
            raise ProtocolError("Battery reserve outside 0..100 percent")
        return value

    async def get_grid_charging(self) -> bool:
        value = (await self.read_property(GRID_CHARGING)).as_int()
        if value not in (0, 1):
            raise ProtocolError("Unknown grid charging value")
        return bool(value)

    async def get_operating_mode(self) -> OperatingMode:
        value = (await self.read_property(OPERATING_MODE)).as_int()
        try:
            return OperatingMode(value)
        except ValueError as exc:
            raise ProtocolError(f"Unknown operating mode {value}") from exc

    async def _set_setting(self, prop: Property, value: int) -> None:
        raw = prop.encode_value(value)
        async with self._operation_lock:
            if (await self._property(prop)).raw == raw:
                return
            await self._property(prop, raw)
            if (await self._property(prop)).raw != raw:
                raise ProtocolError("Write acknowledged but readback differs")

    async def set_verified_settings(self, settings):
        """Read all first, send each changed setting once, then verify all.

        A group is serialized, not atomic. Failure may leave a partially applied
        group. Never replay or automatically roll back an uncertain write.
        """
        encoded = [(prop, prop.encode_value(value)) for prop, value in settings]
        if not encoded or len({prop.code for prop, _ in encoded}) != len(encoded):
            raise ValueError("Settings must be nonempty and unique")
        async with self._operation_lock:
            before = [await self._property(prop) for prop, _ in encoded]
            for (prop, raw), old in zip(encoded, before, strict=True):
                if old.raw != raw:
                    await self._property(prop, raw)
            after = [await self._property(prop) for prop, _ in encoded]
            if any(value.raw != raw for value, (_, raw) in zip(after, encoded, strict=True)):
                raise ProtocolError("Settings readback differs; group may be partially applied")
            return after

    async def set_battery_reserve(self, percent: int) -> int:
        """Set 0..100 whole percent, skip unchanged values, and verify readback."""
        if type(percent) is not int or not 0 <= percent <= 100:
            raise ValueError("Battery reserve must be a whole percent from 0 to 100")
        await self._set_setting(BATTERY_RESERVE, percent)
        return percent

    async def set_grid_charging(self, enabled: bool) -> bool:
        """Allow grid charging; this does not force charging to start."""
        if type(enabled) is not bool:
            raise ValueError("Grid charging must be True or False")
        await self._set_setting(GRID_CHARGING, int(enabled))
        return enabled

    async def set_operating_mode(self, mode: OperatingMode) -> OperatingMode:
        """Select a device mode and verify. Existing schedules remain in effect.

        OFF_GRID deliberately islands the system; it is not backup-only mode.
        Firmware and regional configuration determine which modes are accepted.
        """
        if isinstance(mode, bool) or not isinstance(mode, int):
            raise ValueError("Use an OperatingMode value")
        mode = OperatingMode(mode)
        await self._set_setting(OPERATING_MODE, mode)
        return mode

    async def scan_wifi(self, *, timeout: float = 45) -> list[WifiNetwork]:
        """Scan with the X1 app's identity-only payload (25ac3e0/18ea31c)."""
        if timeout <= 0:
            raise ValueError("Scan timeout must be positive")
        networks: list[WifiNetwork] = []

        def collect(payload: bytes) -> bool:
            page, final = decode_scan_page(payload)
            networks.extend(page)
            if len(networks) > 1024:
                raise ProtocolError("Too many Wi-Fi scan results")
            return final

        try:
            async with asyncio.timeout(timeout), self._operation_lock:
                self._require_session()
                response = await self._transport.request(
                    0x0F, 0x22,
                    self._session.identity(),
                    timeout=timeout,
                )
                check_response(response, "Wi-Fi scan")
                await self._transport.request(
                    0x0F, 0x23, self._session.identity(), response_complete=collect,
                    timeout=timeout,
                )
        except TimeoutError as exc:
            raise RequestTimeout("Timed out scanning Wi-Fi networks") from exc
        return networks

    async def get_wifi_status(self) -> WifiStatus:
        """Query the current SSID and include connection reports seen this session.

        Link flags remain None until reported. The SSID alone is not evidence
        that the inverter is connected to the router or the cloud.
        """
        async with self._operation_lock:
            self._require_session()
            response = await self._transport.request(0x0F, 0x2A, timestamp())
            self._wifi_status = replace(self._wifi_status, ssid=decode_ssid(response))
            return self._wifi_status

    async def configure_wifi(self, ssid: str, password: str) -> WifiStatus:
        """Submit Wi-Fi credentials once. Hardware behavior is unverified.

        Returns acknowledgement status, not proof of connectivity. Follow with
        get_wifi_status(). A timeout can leave configuration applied; never
        automatically retry. Credentials are neither stored on the client nor logged.
        """
        ssid_bytes, password_bytes = ssid.encode("utf-8"), password.encode("utf-8")
        if not 1 <= len(ssid_bytes) <= 32 or b"\x00" in ssid_bytes:
            raise ValueError("SSID must be 1..32 UTF-8 bytes without NUL")
        if b"\x00" in password_bytes or len(password_bytes) > 64:
            raise ValueError("Wi-Fi password must be at most 64 UTF-8 bytes without NUL")
        async with self._operation_lock:
            self._require_session()
            self._wifi_status = WifiStatus()
            # Enter provisioning, then submit SSID and credentials with the
            # default authentication/encryption fields. Each command is sent once.
            preparation = (
                tlv(0xA1, b"\x21") + tlv(0xA2, b"\x01\x01")
                + tlv(0xFE, b"\x03" + timestamp()[2:])
            )
            check_response(
                await self._transport.request(0x0F, 0x59, preparation), "Wi-Fi provisioning"
            )
            await asyncio.sleep(1)
            payload = (
                self._session.identity() + tlv(0xA3, ssid_bytes)
                + tlv(0xA4, b"\x00") + tlv(0xA5, b"\x00") + tlv(0xA6, password_bytes)
            )
            response = await self._transport.request(0x0F, 0x24, payload)
            check_response(response, "Wi-Fi connection")
            self._wifi_status = replace(self._wifi_status, credentials_accepted=True)
            return self._wifi_status

    async def set_modbus_mode(self, mode: ModbusMode, *, force: bool = False) -> ModbusMode:
        """Select disabled/TCP/RTU and verify. Only selecting TCP is hardware-tested.

        Does not imply the LAN port is reachable. Skips an already selected mode.
        """
        mode = ModbusMode(mode)
        async with self._operation_lock:
            before = await self._property(MODBUS_MODE)
            if before.as_int() not in (0, 1, 2):
                raise ProtocolError("Unknown current Modbus mode")
            if before.as_int() == mode and not force:
                return mode
            await self._property(MODBUS_MODE, int(mode))
            await asyncio.sleep(1)
            after = await self._property(MODBUS_MODE)
            if after.as_int() != mode:
                raise ProtocolError("Modbus readback does not match requested mode")
            return mode
