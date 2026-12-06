"""Measurements from X1 attribute reports."""

from dataclasses import dataclass
import math
import struct

from .errors import ProtocolError
from .properties import Property, PropertyValue


@dataclass(frozen=True)
class Readings:
    """Measurements. Missing values are None, never an assumed zero.

    Power is in watts and generation is in watt-hours. Signed power retains
    the device's direction convention.
    """

    soc_percent: float | None = None
    solar_power_w: float | None = None
    battery_power_w: int | None = None
    grid_power_w: float | None = None
    load_power_w: float | None = None
    solar_energy_today_wh: float | None = None
    solar_energy_total_wh: float | None = None

    solar_to_load_power: int | None = None
    solar_to_battery_power: int | None = None
    solar_to_grid_power: int | None = None
    battery_to_load_power: int | None = None
    battery_to_grid_power: int | None = None
    grid_to_battery_power: int | None = None
    grid_to_load_power: int | None = None
    ev_charger_power: int | None = None
    solar_to_ev_charger_power: int | None = None
    grid_to_ev_charger_power: int | None = None
    battery_to_ev_charger_power: int | None = None


# The mode byte is part of the identity: mode 2 uses these codes for settings.
_FIELDS = {
    0x0034: ("solar_to_load_power", "uint32"),
    0x0036: ("solar_to_battery_power", "uint32"),
    0x0038: ("solar_to_grid_power", "uint32"),
    0x003C: ("battery_to_load_power", "uint32"),
    0x003E: ("battery_to_grid_power", "uint32"),
    0x0042: ("grid_to_battery_power", "uint32"),
    0x0044: ("grid_to_load_power", "uint32"),
    0x009F: ("ev_charger_power", "uint32"),
    0x00A1: ("solar_to_ev_charger_power", "uint32"),
    0x00A3: ("grid_to_ev_charger_power", "uint32"),
    0x00A5: ("battery_to_ev_charger_power", "uint32"),
    0x0005: ("soc_percent", "unsigned"),
    0x0032: ("solar_power_w", "float"),
    0x003A: ("battery_power_w", "signed"),
    0x0040: ("grid_power_w", "float"),
    0x004C: ("load_power_w", "float"),
    0x0064: ("solar_energy_today_wh", "float"),
    0x0086: ("solar_energy_total_wh", "float"),
}

READING_PROPERTIES = tuple(
    Property(code, {"unsigned": 2, "signed": 8, "float": 5, "uint32": 3}[encoding], mode=1)
    for code, (_, encoding) in _FIELDS.items()
)


def readings_from_properties(properties: list[PropertyValue]) -> Readings:
    values: dict[str, int | float] = {}
    for prop in properties:
        field_info = _FIELDS.get(prop.property.code)
        if field_info is None:
            raise ProtocolError(f"Unknown measurement property 0x{prop.property.code:04x}")
        name, encoding = field_info
        if name in values:
            raise ProtocolError("Duplicate measurement")
        raw = prop.raw
        number: int | float
        if encoding == "float":
            if len(raw) != 4:
                raise ProtocolError("Invalid float measurement length")
            number = struct.unpack("<f", raw)[0]
            if not math.isfinite(number):
                raise ProtocolError("Non-finite measurement")
        else:
            if len(raw) not in (1, 2, 4):
                raise ProtocolError("Invalid integer measurement length")
            number = int.from_bytes(raw, "little", signed=encoding == "signed")
            if name == "soc_percent":
                number /= 10
                if not 0 <= number <= 100:
                    raise ProtocolError("SOC outside 0..100 percent")
        values[name] = number
    return Readings(**values)  # type: ignore[arg-type]
