"""A5102 device-card voltage reply, verified against Professional 2.7.0."""

import re

from .errors import ProtocolError

VOLTAGE_KEYS = ("inverter_ac_voltage", "pv1_voltage", "pv2_voltage")
CURRENT_KEYS = ("inverter_ac_current_raw", "pv1_current", "pv2_current")
ELECTRICAL_KEYS = VOLTAGE_KEYS + CURRENT_KEYS


def decode_voltages(payload: bytes) -> dict[str, float | None]:
    """Decode type-4 PCS records; missing channels are never assumed zero.

    Family 0x12, request 0x0132, response 0x0932. Dataflow header A1/1/31,
    followed by tag/length/type records. Type 4 is the A5102 PCS: 16 bytes
    serial, then signed LE int16 voltage/current pairs for AC, MPPT1, MPPT2.
    Voltages scale by 0.1, as in the app at 0x2588d98..0x2588f84.
    """
    if payload[:3] != bytes.fromhex("a10131"):
        raise ProtocolError("Invalid voltage report header")
    result = dict.fromkeys(ELECTRICAL_KEYS)
    packs = set()
    offset = 3
    found = False
    while offset < len(payload):
        if len(payload) - offset < 3:
            raise ProtocolError("Truncated voltage record header")
        length, kind = payload[offset + 1 : offset + 3]
        end = offset + 2 + length
        if length < 1 or end > len(payload):
            raise ProtocolError("Truncated voltage record")
        raw = payload[offset + 3 : end]
        if kind == 4:
            if found or len(raw) != 28:
                raise ProtocolError("Ambiguous or invalid A5102 voltage record")
            found = True
            for key, position in zip(VOLTAGE_KEYS, (16, 20, 24), strict=True):
                value = int.from_bytes(raw[position : position + 2], "little", signed=True)
                if value < 0:
                    raise ProtocolError("Invalid negative voltage")
                result[key] = value / 10
            for key, position in zip(CURRENT_KEYS, (18, 22, 26), strict=True):
                result[key] = (
                    int.from_bytes(raw[position : position + 2], "little", signed=True) / 100
                )
        elif kind == 6:
            if len(raw) != 20:
                raise ProtocolError("Invalid battery electrical record")
            try:
                serial = raw[:16].rstrip(b"\x00").decode("ascii")
            except UnicodeDecodeError as exc:
                raise ProtocolError("Invalid battery serial encoding") from exc
            if not re.fullmatch(r"[A-Za-z0-9]{1,16}", serial) or serial in packs:
                raise ProtocolError("Ambiguous battery identity")
            packs.add(serial)
            voltage = int.from_bytes(raw[16:18], "little", signed=True)
            if voltage < 0:
                raise ProtocolError("Invalid battery voltage")
            prefix = f"pack_{serial.lower()}"
            result[prefix + "_voltage"] = voltage / 10
            result[prefix + "_current_raw"] = (
                int.from_bytes(raw[18:20], "little", signed=True) / 100
            )
        offset = end
    return result
