"""Validated Modbus IPv4 configuration; no credential entities."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.text import TextEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controls import CONTROLS, X1Control

if TYPE_CHECKING:
    from . import X1ConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: X1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        X1Text(entry.runtime_data, row) for row in CONTROLS if row.platform == "text"
    )


class X1Text(X1Control, TextEntity):
    _attr_native_min = 7
    _attr_native_max = 15

    @property
    def native_value(self) -> str | None:
        return self._control_value

    async def async_set_value(self, value: str) -> None:
        await self.write(value)
