"""Validated Modbus IPv4 configuration; no credential entities."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.text import TextEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controls import CONTROLS
from .entity import X1ControlEntity

if TYPE_CHECKING:
    from . import X1ConfigEntry

_IPV4_PATTERN = r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: X1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        X1Text(entry.runtime_data, row) for row in CONTROLS if row.platform == "text"
    )


class X1Text(X1ControlEntity, TextEntity):
    """Validated IPv4 configuration text entity."""

    _attr_native_min = 7
    _attr_native_max = 15
    _attr_pattern = _IPV4_PATTERN

    @property
    def native_value(self) -> str | None:
        value = self._control_value
        return value if isinstance(value, str) else None

    async def async_set_value(self, value: str) -> None:
        await self.write(value)
