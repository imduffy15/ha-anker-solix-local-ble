"""Typed property reads, writes and Modbus settings."""

from dataclasses import dataclass, field
from enum import IntEnum
import ipaddress

from .errors import ProtocolError, WriteRejected
from .protocol import parse_tlvs, tlv


class DataType(IntEnum):
    UINT8 = 1
    UINT16 = 2
    UINT32 = 3


class ModbusMode(IntEnum):
    DISABLED = 0
    TCP = 1
    RTU = 2


class OperatingMode(IntEnum):
    SELF_CONSUMPTION = 0
    TIME_OF_USE = 1
    OFF_GRID = 2
    BILL_SAVING = 11
    TIME_SLOTS = 16
    SMART = 20


@dataclass(frozen=True)
class Property:
    code: int
    data_type: int
    mode: int | None = 2

    def __post_init__(self):
        if not 0 <= self.code <= 65535 or not 0 <= self.data_type <= 255:
            raise ValueError("Property code/type out of range")
        if self.mode is not None and not 0 <= self.mode <= 255:
            raise ValueError("Property mode out of range")

    @property
    def prefix(self) -> bytes:
        return bytes((self.data_type,)) + self.code.to_bytes(2, "little")

    def encode_value(self, value: int | bytes) -> bytes:
        if isinstance(value, bytes):
            raw = value
        elif self.data_type in (1, 2, 3):
            size = {1: 1, 2: 2, 3: 4}[self.data_type]
            if not 0 <= value < 1 << (8 * size):
                raise ValueError("Unsigned property value out of range")
            raw = value.to_bytes(size, "little")
        else:
            raise ValueError("Unknown data types require explicit bytes")
        size = {1: 1, 2: 2, 3: 4}.get(self.data_type)
        if size is not None and len(raw) != size:
            raise ValueError("Numeric property has the wrong byte length")
        return raw


@dataclass(frozen=True)
class PropertyValue:
    property: Property
    raw: bytes = field(repr=False)

    def as_int(self, *, signed: bool = False) -> int:
        return int.from_bytes(self.raw, "little", signed=signed)

    def as_text(self) -> str:
        return self.raw.decode("utf-8")

    def as_ipv4(self) -> ipaddress.IPv4Address:
        if len(self.raw) != 4:
            raise ValueError("IPv4 requires four bytes")
        return ipaddress.IPv4Address(self.raw[::-1])


MODBUS_MODE = Property(0x56, DataType.UINT16)
MODBUS_IP = Property(0x57, DataType.UINT32)
MODBUS_PORT = Property(0x59, DataType.UINT16)
MODBUS_SLAVE_ID = Property(0x5A, DataType.UINT16)
MODBUS_BAUD_RATE = Property(0x5B, DataType.UINT16)
OPERATING_MODE = Property(0x00, DataType.UINT16)
BATTERY_RESERVE = Property(0x01, DataType.UINT16)
GRID_CHARGING = Property(0x03, DataType.UINT16)


def property_payload(transaction: int, prop: Property, value: int | bytes | None = None) -> bytes:
    if not 0 <= transaction <= 255:
        raise ValueError("Transaction out of range")
    suffix = (
        (b"" if prop.mode is None else bytes((prop.mode,)))
        if value is None
        else prop.encode_value(value)
    )
    return (
        tlv(0xA1, b"\x21")
        + tlv(0xA2, bytes((1, transaction)))
        + tlv(0xA3, b"\x01\x01")
        + tlv(0xA4, prop.prefix + suffix)
    )


def response_transaction(payload: bytes) -> int | None:
    if len(payload) < 4:
        return None
    fields = parse_tlvs(payload[1:])
    value = fields.get(0xA2, b"")
    return value[1] if len(value) == 2 and value[0] == 1 else None


def property_response(
    payload: bytes, transaction: int, prop: Property, *, write: bool = False
) -> PropertyValue | int:
    if len(payload) < 4 or payload[0] != 0:
        raise ProtocolError("Unsuccessful or truncated attribute response")
    fields = parse_tlvs(payload[1:])
    if len(fields.get(0xA1, b"")) != 1:
        raise ProtocolError("Invalid attribute response header")
    if fields.get(0xA2) != bytes((1, transaction)) or fields.get(0xA3) != b"\x01\x01":
        raise ProtocolError("Attribute transaction/count mismatch")
    value = fields.get(0xA4, b"")
    if len(value) < 3 or value[1:3] != prop.prefix[1:3]:
        raise ProtocolError("Attribute property mismatch")
    if write:
        if len(value) != 4:
            raise ProtocolError("Invalid write acknowledgement length")
        if value[3] != 6:
            raise WriteRejected(prop.code, value[3])
        return value[3]
    if value[0] != prop.data_type:
        raise ProtocolError("Attribute type mismatch")
    prefix = prop.prefix + (b"" if prop.mode is None else bytes((prop.mode,)))
    if not value.startswith(prefix):
        raise ProtocolError("Attribute mode mismatch")
    raw = value[len(prefix) :]
    size = {1: 1, 2: 2, 3: 4}.get(prop.data_type)
    if size is not None and len(raw) != size:
        raise ProtocolError("Invalid numeric attribute length")
    return PropertyValue(prop, raw)
