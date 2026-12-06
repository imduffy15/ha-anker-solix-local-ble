"""Async BLE client for Anker SOLIX X1. Opening a client authenticates without changing settings."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
import logging
from typing import Any

from .errors import DisconnectedError, ProtocolError, RequestTimeout
from .properties import (
    Property,
    PropertyValue,
    property_payload,
    property_response,
    response_transaction,
)
from .protocol import NOTIFY_UUID, SERVICE_UUID, Frame, timestamp, tlv
from .session import Session
from .transport import Transport
from .voltage import ElectricalReadings, decode_voltages
from .wifi import (
    WifiNetwork,
    WifiStatus,
    check_response,
    decode_network_report,
    decode_scan_page,
    decode_ssid,
)

_LOG = logging.getLogger(__name__)


class SolixClient:
    """X1 secure BLE client using an injected Home Assistant Bleak connection factory.

    ``user_id`` is the owner's Anker account ID, not email or device serial.
    Read and write properties using explicit schemas. No operations are retried.
    """

    def __init__(
        self,
        device: Any,
        *,
        user_id: str,
        connection_factory: Callable[..., Awaitable[Any]],
        timeout: float = 15,
        connect_timeout: float = 30,
        settle_seconds: float = 3.5,
        chunk_size: int = 244,
    ) -> None:
        if not 0 <= settle_seconds <= 30 or timeout <= 0 or connect_timeout <= 0:
            raise ValueError("Invalid timing configuration")
        if not 1 <= chunk_size <= 244:
            raise ValueError("Chunk size must be 1..244")
        if not 1 <= len(user_id.encode()) <= 255:
            raise ValueError("An owner account user ID is required")
        self._device, self._user_id = device, user_id
        self._connection_factory = connection_factory
        self._timeout, self._connect_timeout = timeout, connect_timeout
        self._settle, self._chunk = settle_seconds, chunk_size
        self._ble: Any = None
        self._transport: Transport | None = None
        self._session: Session | None = None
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
                    self._wifi_status,
                    wifi_connected=changes.get("wifi_connected", self._wifi_status.wifi_connected),
                    cloud_connected=changes.get(
                        "cloud_connected", self._wifi_status.cloud_connected
                    ),
                    reported_at=datetime.now(UTC),
                )
        elif packet.opcode == 0x824 and packet.payload:
            self._wifi_status = replace(
                self._wifi_status,
                connection_result=packet.payload[0],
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

    def _disconnected(self, _client: Any) -> None:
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
                async with asyncio.timeout(self._connect_timeout):
                    ble = await self._connection_factory(self._device, self._disconnected)
                self._ble = ble
                if not ble.is_connected:
                    raise DisconnectedError("Connection factory returned a disconnected client")
                if not ble.services or ble.services.get_service(SERVICE_UUID) is None:
                    raise ProtocolError("Anker service missing")
                transport = Transport(
                    ble,
                    timeout=self._timeout,
                    chunk_size=self._chunk,
                    on_notification=self._notification,
                )
                session = Session(transport, self._user_id)
                self._transport = transport
                self._session = session
                self._transaction = 0
                await ble.start_notify(NOTIFY_UUID, transport.notify)
                await asyncio.sleep(self._settle)
                await session.handshake()
                await session.authenticate()
            except BaseException:
                await self._disconnect(suppress_errors=True)
                raise

    async def _disconnect(self, *, suppress_errors: bool = False) -> None:
        ble, self._ble = self._ble, None
        if self._session:
            self._session.authenticated = False
        if self._transport:
            self._transport.close()
        try:
            if ble is not None:
                await ble.disconnect()
        except Exception:
            if not suppress_errors:
                raise
            _LOG.debug("Ignoring BLE disconnect error during teardown")
        finally:
            self._session = None
            self._transport = None

    async def disconnect(self) -> None:
        async with self._lifecycle_lock:
            await self._disconnect()

    def _require_session(self) -> None:
        if not self.connected:
            raise DisconnectedError("Connect and authenticate before accessing the device")

    async def _property(
        self, prop: Property, value: int | bytes | None = None
    ) -> PropertyValue | int:
        self._require_session()
        assert self._transport is not None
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
            result = await self._property(prop)
            assert isinstance(result, PropertyValue)
            return result

    async def read_properties(self, properties: Sequence[Property]) -> list[PropertyValue]:
        """Sequential reads, preserving order. Not an atomic device snapshot."""
        async with self._operation_lock:
            results: list[PropertyValue] = []
            for prop in properties:
                result = await self._property(prop)
                assert isinstance(result, PropertyValue)
                results.append(result)
            return results

    async def read_voltages(self) -> ElectricalReadings:
        """Read A5102 AC, MPPT, and battery-pack electrical measurements."""
        async with self._operation_lock:
            self._require_session()
            assert self._transport is not None
            response = await self._transport.request(0x12, 0x0132, tlv(0xA1, b"\x21"))
            return decode_voltages(response)

    async def set_verified_settings(
        self, settings: Sequence[tuple[Property, int | bytes]]
    ) -> list[PropertyValue]:
        """Read all first, send each changed setting once, then verify all.

        A group is serialized, not atomic. Failure may leave a partially applied
        group. Never replay or automatically roll back an uncertain write.
        """
        encoded = [(prop, prop.encode_value(value)) for prop, value in settings]
        if not encoded or len({prop.code for prop, _ in encoded}) != len(encoded):
            raise ValueError("Settings must be nonempty and unique")
        async with self._operation_lock:
            before: list[PropertyValue] = []
            for prop, _ in encoded:
                item = await self._property(prop)
                assert isinstance(item, PropertyValue)
                before.append(item)
            wrote = False
            for (prop, raw), old in zip(encoded, before, strict=True):
                if old.raw != raw:
                    await self._property(prop, raw)
                    wrote = True
            if not wrote:
                return before
            after: list[PropertyValue] = []
            for prop, _ in encoded:
                item = await self._property(prop)
                assert isinstance(item, PropertyValue)
                after.append(item)
            if any(value.raw != raw for value, (_, raw) in zip(after, encoded, strict=True)):
                raise ProtocolError("Settings readback differs; group may be partially applied")
            return after

    async def scan_wifi(self, *, timeout: float = 45) -> list[WifiNetwork]:
        """Scan nearby Wi-Fi networks from the inverter."""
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
                assert self._transport is not None and self._session is not None
                response = await self._transport.request(
                    0x0F, 0x22, self._session.identity(), timeout=timeout
                )
                check_response(response, "Wi-Fi scan")
                await self._transport.request(
                    0x0F,
                    0x23,
                    self._session.identity(),
                    response_complete=collect,
                    timeout=timeout,
                )
        except TimeoutError as exc:
            raise RequestTimeout("Timed out scanning Wi-Fi networks") from exc
        return networks

    async def get_wifi_status(self) -> WifiStatus:
        """Query the current SSID and include connection reports seen this session."""
        async with self._operation_lock:
            self._require_session()
            assert self._transport is not None
            response = await self._transport.request(0x0F, 0x2A, timestamp())
            self._wifi_status = replace(self._wifi_status, ssid=decode_ssid(response))
            return self._wifi_status

    async def configure_wifi(self, ssid: str, password: str) -> WifiStatus:
        """Submit Wi-Fi credentials once. Never stored on the client or logged."""
        ssid_bytes, password_bytes = ssid.encode("utf-8"), password.encode("utf-8")
        if not 1 <= len(ssid_bytes) <= 32 or b"\x00" in ssid_bytes:
            raise ValueError("SSID must be 1..32 UTF-8 bytes without NUL")
        if b"\x00" in password_bytes or len(password_bytes) > 64:
            raise ValueError("Wi-Fi password must be at most 64 UTF-8 bytes without NUL")
        async with self._operation_lock:
            self._require_session()
            assert self._transport is not None and self._session is not None
            self._wifi_status = WifiStatus()
            preparation = (
                tlv(0xA1, b"\x21") + tlv(0xA2, b"\x01\x01") + tlv(0xFE, b"\x03" + timestamp()[2:])
            )
            check_response(
                await self._transport.request(0x0F, 0x59, preparation), "Wi-Fi provisioning"
            )
            await asyncio.sleep(1)
            payload = (
                self._session.identity()
                + tlv(0xA3, ssid_bytes)
                + tlv(0xA4, b"\x00")
                + tlv(0xA5, b"\x00")
                + tlv(0xA6, password_bytes)
            )
            response = await self._transport.request(0x0F, 0x24, payload)
            check_response(response, "Wi-Fi connection")
            self._wifi_status = replace(self._wifi_status, credentials_accepted=True)
            return self._wifi_status
