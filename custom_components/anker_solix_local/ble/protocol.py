"""Pure codecs for the X1 FF09 / AES-GCM protocol."""

from dataclasses import dataclass, field
from functools import reduce
from operator import xor as _xor
import struct
import time

from .errors import ProtocolError

ADVERTISEMENT_UUID = "0000ff09-0000-1000-8000-00805f9b34fb"
SERVICE_UUID = "8c850001-0302-41c5-b46e-cf057c562025"
WRITE_UUID = "8c850002-0302-41c5-b46e-cf057c562025"
NOTIFY_UUID = "8c850003-0302-41c5-b46e-cf057c562025"
BOOTSTRAP_KEY = bytes.fromhex("b8ff7422955d4eb6d554a2c470280559")
BOOTSTRAP_IV = bytes.fromhex("6ba3e3f2f3a60f2971ce5d1f")
AAD = bytes.fromhex("3322110077665544bbaa9988ffeeddcc")
ENCRYPTED_FLAG = 0x40
RESPONSE_FLAG = 0x08
MAX_FRAME = 8192


def tlv(tag: int, value: bytes) -> bytes:
    if not 0 <= tag <= 255 or len(value) > 255:
        raise ValueError("TLV tag/length exceeds one byte")
    return bytes((tag, len(value))) + value


def parse_tlvs(data: bytes) -> dict[int, bytes]:
    result = {}
    while data:
        if len(data) < 2 or len(data) < data[1] + 2:
            raise ProtocolError("Truncated TLV")
        tag, length = data[:2]
        if tag in result:
            raise ProtocolError("Duplicate TLV tag")
        result[tag] = data[2 : 2 + length]
        data = data[2 + length :]
    return result


def timestamp(value: int | None = None) -> bytes:
    return tlv(0xA1, struct.pack("<I", int(time.time()) if value is None else value))


def checksum(data: bytes) -> int:
    return reduce(_xor, data, 0)


@dataclass(frozen=True)
class Frame:
    function: int
    opcode: int  # logical opcode, encryption bit removed; response bit retained
    payload: bytes = field(repr=False)
    encrypted: bool = True
    header_control: int = 0  # Independent of version; device notifications may use 1.

    def encode(self) -> bytes:
        if not 0 <= self.function <= 255 or not 0 <= self.opcode <= 0xFFFF:
            raise ValueError("Function/opcode out of range")
        if self.opcode & 0x4000 or len(self.payload) + 10 > MAX_FRAME:
            raise ValueError("Opcode contains encryption flag or frame is too large")
        if not 0 <= self.header_control <= 255:
            raise ValueError("Header control out of range")
        wire_opcode = self.opcode | (0x4000 if self.encrypted else 0)
        packet = (
            b"\xff\x09"
            + struct.pack("<H", len(self.payload) + 10)
            + bytes((3, self.header_control, self.function))
            + wire_opcode.to_bytes(2, "big")
            + self.payload
        )
        return packet + bytes((checksum(packet),))


class Framer:
    """Reassemble arbitrary notification boundaries; fail closed on corruption."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[Frame]:
        self._buffer.extend(data)
        packets = []
        try:
            while len(self._buffer) >= 4:
                if self._buffer[:2] != b"\xff\x09":
                    raise ProtocolError("Unexpected frame header")
                length = int.from_bytes(self._buffer[2:4], "little")
                if not 10 <= length <= MAX_FRAME:
                    raise ProtocolError("Invalid frame length")
                if len(self._buffer) < length:
                    break
                packet = bytes(self._buffer[:length])
                del self._buffer[:length]
                if packet[4] != 3:
                    raise ProtocolError("Invalid frame version")
                if checksum(packet):
                    raise ProtocolError("Invalid frame checksum")
                packets.append(
                    Frame(
                        packet[6],
                        int.from_bytes(packet[7:9], "big") & ~0x4000,
                        packet[9:-1],
                        bool(packet[7] & ENCRYPTED_FLAG),
                        packet[5],
                    )
                )
        except ProtocolError:
            self._buffer.clear()
            raise
        return packets
