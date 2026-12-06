"""Explicit writable schemas; never expose arbitrary register writes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from ipaddress import IPv4Address
from typing import Any

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .ble.properties import Property
from .coordinator import X1Coordinator, build_device_info
from .diagnostics import FIELDS


@dataclass(frozen=True)
class Control:
    key: str
    name: str
    platform: str
    options: tuple[tuple[int, str], ...] = ()  # (wire value, label)
    minimum: float = 0
    maximum: float = 1
    step: float = 1
    scale: int = 1
    unit: str | None = None
    icon: str | None = None

    @property
    def prop(self) -> Property:
        row = FIELDS[self.key]
        return Property(row[2], row[3], row[4])

    def encode(self, value: Any) -> int:
        if self.platform == "text":
            return int(IPv4Address(value))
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
        if not number.is_finite() or not Decimal(str(self.minimum)) <= number <= Decimal(
            str(self.maximum)
        ):
            raise ValueError("Value outside allowed range")
        if (number - Decimal(str(self.minimum))) % Decimal(str(self.step)):
            raise ValueError("Value does not match step")
        return int(number * self.scale)

    def decode(self, raw: Any) -> Any:
        if self.platform == "text":
            try:
                return str(IPv4Address(raw)) if raw is not None else None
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
    Control("modbus_i_p", "Modbus IP", "text", icon="mdi:ip-network"),
    Control(
        "shift_mode",
        "Operating mode",
        "select",
        (
            (0, "Self consumption"),
            (1, "Time of use"),
            (2, "Off grid"),
            (11, "Bill saving"),
            (16, "Time slots"),
            (20, "Smart"),
        ),
        icon="mdi:tune",
    ),
    Control(
        "modbus_choose",
        "Modbus mode",
        "select",
        ((0, "Disabled"), (1, "TCP"), (2, "RTU")),
        icon="mdi:lan",
    ),
    Control(
        "modbus_baud_rate",
        "Modbus baud rate",
        "select",
        tuple(enumerate(("9600", "14400", "19200", "38400", "57600", "115200"))),
        icon="mdi:serial-port",
    ),
    Control(
        "heat_pump_mode",
        "Heat pump mode",
        "select",
        ((0, "Manual"), (1, "Automatic"), (2, "Schedule")),
        icon="mdi:heat-pump",
    ),
    Control(
        "battery_reserve",
        "Battery reserve",
        "number",
        maximum=100,
        unit="%",
        icon="mdi:battery-charging-medium",
    ),
    Control(
        "peak_shaving_value",
        "Peak shaving limit",
        "number",
        maximum=60000,
        unit="W",
        icon="mdi:chart-bell-curve-cumulative",
    ),
    Control(
        "modbus_port",
        "Modbus TCP port",
        "number",
        minimum=1,
        maximum=65535,
        icon="mdi:lan",
    ),
    Control(
        "modbus_slave_id",
        "Modbus slave ID",
        "number",
        minimum=1,
        maximum=247,
        icon="mdi:serial-port",
    ),
    Control(
        "heat_pump_active_rate_power",
        "Heat pump activation power",
        "number",
        minimum=500,
        maximum=30000,
        unit="W",
        icon="mdi:heat-pump",
    ),
    Control(
        "heat_pump_active_time",
        "Heat pump active time",
        "number",
        minimum=5,
        maximum=300,
        unit="min",
        icon="mdi:heat-pump",
    ),
    Control(
        "heat_pump_starting_protection_delay",
        "Heat pump restart delay",
        "number",
        minimum=5,
        maximum=60,
        unit="min",
        icon="mdi:heat-pump",
    ),
    Control(
        "software_power_export_limit_input",
        "Software export limit",
        "number",
        maximum=100,
        step=0.1,
        scale=10,
        unit="%",
        icon="mdi:transmission-tower-export",
    ),
    Control(
        "hardware_power_export_limit_input",
        "Hardware export limit",
        "number",
        maximum=100,
        step=0.1,
        scale=10,
        unit="%",
        icon="mdi:transmission-tower-export",
    ),
    *(
        Control(key, name, "switch", icon=icon)
        for key, name, icon in (
            ("grid_charging", "Allow grid charging", "mdi:transmission-tower-import"),
            ("peak_shaving", "Peak shaving", "mdi:chart-bell-curve-cumulative"),
            ("manual_backup_power_enable", "Scheduled backup", "mdi:battery-clock"),
            ("auto_disaster", "Storm guard", "mdi:weather-lightning-rainy"),
            ("heat_pump_s_g_enable", "Heat pump SG Ready", "mdi:heat-pump"),
            ("heat_pump_work", "Heat pump manual output", "mdi:heat-pump"),
            (
                "software_power_export_limit_enable",
                "Software export limiting",
                "mdi:transmission-tower-export",
            ),
            (
                "hardware_power_export_limit_enable",
                "Hardware export limiting",
                "mdi:transmission-tower-export",
            ),
            ("power_on_or_off", "System power", "mdi:power"),
        )
    ),
)
CONTROL_MAP = {row.key: row for row in CONTROLS}


class X1Control(CoordinatorEntity[X1Coordinator]):
    """Base entity for verified configuration controls."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: X1Coordinator, description: Control) -> None:
        super().__init__(coordinator)
        self.description = description
        self.key = description.key
        self._attr_name = description.name
        if description.icon:
            self._attr_icon = description.icon
        unique_prefix = coordinator.entry.unique_id or coordinator.entry.entry_id
        self._attr_unique_id = f"{unique_prefix}_control_{self.key}"
        self._attr_device_info = build_device_info(coordinator.entry)

    @property
    def _control_value(self) -> Any:
        raw = self.coordinator.data.get("diagnostics", {}).get(self.key, {}).get("value")
        return self.description.decode(raw)

    @property
    def available(self) -> bool:
        row = self.coordinator.data.get("diagnostics", {}).get(self.key, {})
        stamp = row.get("read_at")
        return (
            super().available
            and not self.coordinator.control_busy
            and stamp is not None
            and (datetime.now(UTC) - stamp).total_seconds() <= max(90, FIELDS[self.key][5] * 2)
            and self._control_value is not None
        )

    async def write(self, value: Any) -> None:
        try:
            raw = self.description.encode(value)
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        await self.coordinator.async_write_settings({self.key: (self.description.prop, raw)})
