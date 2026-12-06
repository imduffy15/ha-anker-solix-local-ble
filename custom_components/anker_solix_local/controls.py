"""Explicit writable control schemas; never expose arbitrary register writes."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from ipaddress import IPv4Address
from typing import Any, Literal

from homeassistant.components.number import NumberDeviceClass
from homeassistant.const import PERCENTAGE, UnitOfPower, UnitOfTime

from .ble.properties import Property
from .fields import FIELDS

ControlPlatform = Literal["select", "number", "switch", "text"]


@dataclass(frozen=True, slots=True)
class Control:
    """Typed codec and metadata for one writable X1 configuration property."""

    key: str
    platform: ControlPlatform
    options: tuple[tuple[int, str], ...] = ()  # (wire value, label)
    minimum: float = 0
    maximum: float = 1
    step: float = 1
    scale: int = 1
    unit: str | None = None
    device_class: NumberDeviceClass | None = None

    @property
    def prop(self) -> Property:
        return FIELDS[self.key].prop

    def encode(self, value: Any) -> int:
        if self.platform == "text":
            if not isinstance(value, str):
                raise ValueError("Expected an IPv4 address string")
            return int(IPv4Address(value.strip()))
        if self.platform == "switch":
            if type(value) is not bool:
                raise ValueError("Expected on or off")
            return int(value)
        if self.platform == "select":
            for raw, label in self.options:
                if value == label:
                    return raw
            raise ValueError("Unsupported option")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Expected a number")
        number = Decimal(str(value))
        minimum = Decimal(str(self.minimum))
        maximum = Decimal(str(self.maximum))
        step = Decimal(str(self.step))
        if not number.is_finite() or not minimum <= number <= maximum:
            raise ValueError("Value outside allowed range")
        if (number - minimum) % step:
            raise ValueError("Value does not match step")
        return int((number * self.scale).to_integral_exact())

    def decode(self, raw: Any) -> Any:
        if self.platform == "text":
            if not isinstance(raw, str):
                return None
            try:
                return str(IPv4Address(raw))
            except ValueError:
                return None
        if self.platform == "switch":
            return bool(raw) if raw in (0, 1) else None
        if self.platform == "select":
            return dict(self.options).get(raw)
        if not isinstance(raw, int) or isinstance(raw, bool):
            return None
        value = raw / self.scale
        return value if self.minimum <= value <= self.maximum else None


CONTROLS: tuple[Control, ...] = (
    Control("modbus_i_p", "text"),
    Control(
        "shift_mode",
        "select",
        (
            (0, "Self consumption"),
            (1, "Time of use"),
            (2, "Off grid"),
            (11, "Bill saving"),
            (16, "Time slots"),
            (20, "Smart"),
        ),
    ),
    Control(
        "modbus_choose",
        "select",
        ((0, "Disabled"), (1, "TCP"), (2, "RTU")),
    ),
    Control(
        "modbus_baud_rate",
        "select",
        tuple(enumerate(("9600", "14400", "19200", "38400", "57600", "115200"))),
    ),
    Control(
        "heat_pump_mode",
        "select",
        ((0, "Manual"), (1, "Automatic"), (2, "Schedule")),
    ),
    Control(
        "battery_reserve",
        "number",
        maximum=100,
        unit=PERCENTAGE,
    ),
    Control(
        "peak_shaving_value",
        "number",
        maximum=60000,
        unit=UnitOfPower.WATT,
        device_class=NumberDeviceClass.POWER,
    ),
    Control(
        "modbus_port",
        "number",
        minimum=1,
        maximum=65535,
    ),
    Control(
        "modbus_slave_id",
        "number",
        minimum=1,
        maximum=247,
    ),
    Control(
        "heat_pump_active_rate_power",
        "number",
        minimum=500,
        maximum=30000,
        unit=UnitOfPower.WATT,
        device_class=NumberDeviceClass.POWER,
    ),
    Control(
        "heat_pump_active_time",
        "number",
        minimum=5,
        maximum=300,
        unit=UnitOfTime.MINUTES,
        device_class=NumberDeviceClass.DURATION,
    ),
    Control(
        "heat_pump_starting_protection_delay",
        "number",
        minimum=5,
        maximum=60,
        unit=UnitOfTime.MINUTES,
        device_class=NumberDeviceClass.DURATION,
    ),
    Control(
        "software_power_export_limit_input",
        "number",
        maximum=100,
        step=0.1,
        scale=10,
        unit=PERCENTAGE,
    ),
    Control(
        "hardware_power_export_limit_input",
        "number",
        maximum=100,
        step=0.1,
        scale=10,
        unit=PERCENTAGE,
    ),
    *(
        Control(key, "switch")
        for key in (
            "grid_charging",
            "peak_shaving",
            "manual_backup_power_enable",
            "auto_disaster",
            "heat_pump_s_g_enable",
            "heat_pump_work",
            "software_power_export_limit_enable",
            "hardware_power_export_limit_enable",
            "power_on_or_off",
        )
    ),
)

CONTROL_MAP: dict[str, Control] = {control.key: control for control in CONTROLS}

# Fields backed by coupled multi-property select controls (Country/Grid Profile & Timezone).
COUPLED_CONTROL_KEYS: frozenset[str] = frozenset(
    {"grid_profile", "country", "region_spec", "time_zone_setting", "posix"}
)

# All field keys needed for configuration controls to become available promptly.
ALL_CONTROL_FIELD_KEYS: frozenset[str] = frozenset(CONTROL_MAP) | COUPLED_CONTROL_KEYS

# Fields that already have a dedicated 1:1 Configuration entity and do not need
# a redundant read-only diagnostic sensor on the device page.
# (grid_profile and country still keep read-only diagnostic sensors so non-EU /
# unknown hardware codes remain visible even when the EU select is unavailable.)
REDUNDANT_SENSOR_KEYS: frozenset[str] = frozenset(CONTROL_MAP) | frozenset(
    {"time_zone_setting", "posix"}
)
