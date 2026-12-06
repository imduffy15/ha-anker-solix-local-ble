"""A5102 device-card electrical reply, verified against Professional 2.7.0."""

from __future__ import annotations

from dataclasses import dataclass
import re

from .errors import ProtocolError

_PACK_SERIAL_RE = re.compile(r"[A-Za-z0-9]{1,16}")


@dataclass(frozen=True, slots=True)
class PackElectrical:
    """Electrical measurements for one battery pack keyed by its ASCII serial."""

    serial: str
    voltage_v: float
    current_raw_a: float


@dataclass(frozen=True, slots=True)
class ElectricalReadings:
    """Typed A5102 PCS and battery-pack electrical readings.

    Missing channels stay ``None`` and are never assumed zero.
    """

    inverter_ac_voltage: float | None = None
    inverter_ac_current_raw: float | None = None
    pv1_voltage: float | None = None
    pv1_current: float | None = None
    pv2_voltage: float | None = None
    pv2_current: float | None = None
    packs: tuple[PackElectrical, ...] = ()


def decode_voltages(payload: bytes) -> ElectricalReadings:
    """Decode type-4 PCS and type-6 battery-pack records from a 0x0932 reply.

    Family 0x12, request 0x0132, response 0x0932. Dataflow header A1/1/31,
    followed by tag/length/type records. Type 4 is the A5102 PCS: 16 bytes
    serial, then signed LE int16 voltage/current pairs for AC, MPPT1, MPPT2.
    Voltages scale by 0.1 V and currents by 0.01 A.
    """
    if payload[:3] != b"\xa1\x01\x31":
        raise ProtocolError("Invalid voltage report header")

    ac_v: float | None = None
    ac_i: float | None = None
    pv1_v: float | None = None
    pv1_i: float | None = None
    pv2_v: float | None = None
    pv2_i: float | None = None
    packs: list[PackElectrical] = []
    seen_serials: set[str] = set()
    found_pcs = False
    offset = 3

    while offset < len(payload):
        if len(payload) - offset < 3:
            raise ProtocolError("Truncated voltage record header")
        length, kind = payload[offset + 1 : offset + 3]
        end = offset + 2 + length
        if length < 1 or end > len(payload):
            raise ProtocolError("Truncated voltage record")
        raw = payload[offset + 3 : end]

        if kind == 4:
            if found_pcs or len(raw) != 28:
                raise ProtocolError("Ambiguous or invalid A5102 voltage record")
            found_pcs = True
            voltages: list[float] = []
            for pos in (16, 20, 24):
                value = int.from_bytes(raw[pos : pos + 2], "little", signed=True)
                if value < 0:
                    raise ProtocolError("Invalid negative voltage")
                voltages.append(value / 10)
            ac_v, pv1_v, pv2_v = voltages
            ac_i = int.from_bytes(raw[18:20], "little", signed=True) / 100
            pv1_i = int.from_bytes(raw[22:24], "little", signed=True) / 100
            pv2_i = int.from_bytes(raw[26:28], "little", signed=True) / 100
        elif kind == 6:
            if len(raw) != 20:
                raise ProtocolError("Invalid battery electrical record")
            try:
                serial = raw[:16].rstrip(b"\x00").decode("ascii")
            except UnicodeDecodeError as exc:
                raise ProtocolError("Invalid battery serial encoding") from exc
            if not _PACK_SERIAL_RE.fullmatch(serial) or serial in seen_serials:
                raise ProtocolError("Ambiguous battery identity")
            seen_serials.add(serial)
            voltage = int.from_bytes(raw[16:18], "little", signed=True)
            if voltage < 0:
                raise ProtocolError("Invalid battery voltage")
            current = int.from_bytes(raw[18:20], "little", signed=True) / 100
            packs.append(
                PackElectrical(serial=serial, voltage_v=voltage / 10, current_raw_a=current)
            )
        offset = end

    return ElectricalReadings(
        inverter_ac_voltage=ac_v,
        inverter_ac_current_raw=ac_i,
        pv1_voltage=pv1_v,
        pv1_current=pv1_i,
        pv2_voltage=pv2_v,
        pv2_current=pv2_i,
        packs=tuple(packs),
    )
