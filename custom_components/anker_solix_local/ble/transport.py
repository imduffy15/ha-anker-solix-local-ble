"""Serialized encrypted GATT requests."""

import asyncio
from collections.abc import Callable
import logging
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import DisconnectedError, ProtocolError, RequestTimeout
from .protocol import AAD, BOOTSTRAP_IV, BOOTSTRAP_KEY, Frame, Framer, WRITE_UUID

_LOG = logging.getLogger(__name__)


class Transport:
    """A connected Bleak-compatible client; caller subscribes ``notify``.

    One request is in flight at a time. Timeout, cancellation, or bad crypto
    invalidates the transport so a late reply cannot satisfy another request.
    No command is automatically retransmitted. Notifications contain plaintext
    after decryption; the library never logs their contents.
    """

    def __init__(
        self, client, *, timeout: float = 15, chunk_size: int = 244,
        on_notification: Callable[[Frame], None] | None = None,
    ):
        if timeout <= 0 or not 1 <= chunk_size <= 244:
            raise ValueError("Invalid timeout or chunk size")
        self.client = client
        self.timeout, self.chunk_size = timeout, chunk_size
        self._key, self._iv = BOOTSTRAP_KEY, BOOTSTRAP_IV
        self._framer = Framer()
        self._lock = asyncio.Lock()
        self._pending = None
        self._expected = None
        self._matcher = None
        self._response_complete = None
        self._on_notification = on_notification
        self._closed = False
        self._reports: asyncio.Queue[bytes | Exception] = asyncio.Queue(maxsize=1)

    def clear_reports(self) -> None:
        """Discard a previous report before requesting fresh measurements."""
        while not self._reports.empty():
            self._reports.get_nowait()

    def _put_report(self, report: bytes | Exception) -> None:
        self.clear_reports()
        self._reports.put_nowait(report)

    async def next_report(self, timeout: float) -> bytes:
        if self._closed:
            raise DisconnectedError("Bluetooth session disconnected")
        try:
            async with asyncio.timeout(timeout):
                report = await self._reports.get()
        except TimeoutError as exc:
            raise RequestTimeout("Timed out waiting for X1 readings") from exc
        if isinstance(report, Exception):
            raise report
        return report

    def set_keys(self, key: bytes, iv: bytes) -> None:
        if len(key) != 16 or len(iv) != 12:
            raise ValueError("X1 requires a 16-byte key and 12-byte IV")
        self._key, self._iv = key, iv

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self, error: Exception | None = None) -> None:
        self._closed = True
        self._key, self._iv = b"", b""
        self._put_report(error or DisconnectedError("Bluetooth session disconnected"))
        if self._pending is not None and not self._pending.done():
            self._pending.set_exception(
                error or DisconnectedError("Bluetooth session disconnected")
            )

    def notify(self, _characteristic, data: bytearray) -> None:
        if self._closed:
            return
        try:
            for wire in self._framer.feed(bytes(data)):
                payload = (
                    AESGCM(self._key).decrypt(self._iv, wire.payload, AAD)
                    if wire.encrypted
                    else wire.payload
                )
                packet = Frame(
                    wire.function, wire.opcode, payload, wire.encrypted, wire.header_control
                )
                if self._on_notification is not None and packet.encrypted:
                    self._on_notification(packet)
                _LOG.debug(
                    "RX function=%02x opcode=%04x bytes=%d",
                    packet.function,
                    packet.opcode,
                    len(wire.payload) + 10,
                )
                matching = self._expected == (packet.function, packet.opcode)
                if (packet.function, packet.opcode) == (0x12, 0x0102):
                    if not packet.encrypted:
                        raise ProtocolError("Expected encrypted readings report")
                    self._put_report(payload)
                if matching and not packet.encrypted:
                    raise ProtocolError("Expected encrypted response")
                # Status failures need to reach the caller even without a transaction.
                if matching and self._matcher is not None and payload[:1] == b"\x00":
                    matching = self._matcher(payload)
                if matching and self._pending is not None and not self._pending.done():
                    if self._response_complete is None or self._response_complete(payload):
                        self._pending.set_result(payload)
        except (ProtocolError, InvalidTag, ValueError):
            self.close(ProtocolError("Invalid notification framing or authentication"))

    async def request(
        self,
        function: int,
        opcode: int,
        payload: bytes,
        *,
        matcher: Callable[[bytes], bool] | None = None,
        response_complete: Callable[[bytes], bool] | None = None,
        timeout: float | None = None,
    ) -> bytes:
        if timeout is not None and timeout <= 0:
            raise ValueError("Request timeout must be positive")
        async with self._lock:
            if self._closed:
                raise DisconnectedError("Reconnect before sending another request")
            if opcode & 0x4800:
                raise ValueError("Request opcode contains response/encryption flags")
            char = self.client.services.get_characteristic(WRITE_UUID)
            if char is None:
                raise ProtocolError("Anker write characteristic missing")
            response = "write-without-response" not in char.properties
            if response and "write" not in char.properties:
                raise ProtocolError("Anker characteristic is not writable")
            limit = self.client.mtu_size - 3 if response else char.max_write_without_response_size
            chunk_size = min(limit, self.chunk_size)
            if chunk_size < 1:
                raise ProtocolError("Invalid GATT write limit")
            wire = Frame(
                function, opcode, AESGCM(self._key).encrypt(self._iv, payload, AAD)
            ).encode()
            _LOG.debug(
                "TX function=%02x opcode=%04x bytes=%d chunk=%d",
                function,
                opcode,
                len(wire),
                chunk_size,
            )
            self._pending = asyncio.get_running_loop().create_future()
            self._expected = (function, opcode | 0x0800)
            self._matcher = matcher
            self._response_complete = response_complete
            try:
                async with asyncio.timeout(self.timeout if timeout is None else timeout):
                    for offset in range(0, len(wire), chunk_size):
                        await self.client.write_gatt_char(
                            char, wire[offset : offset + chunk_size], response=response
                        )
                        if offset + chunk_size < len(wire):
                            await asyncio.sleep(0.03)
                    return await self._pending
            except TimeoutError as exc:
                self.close()
                raise RequestTimeout(
                    f"Timed out on {function:02x}/{opcode:04x}; reconnect, do not blindly repeat writes"
                ) from exc
            except BaseException:
                self.close()
                raise
            finally:
                if self._pending.done() and not self._pending.cancelled():
                    self._pending.exception()  # consume any close error after a GATT failure
                elif not self._pending.done():
                    self._pending.cancel()
                self._pending = self._expected = self._matcher = None
                self._response_complete = None
