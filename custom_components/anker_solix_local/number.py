"""Validated numeric configuration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controls import CONTROLS, Control, X1Control
from .coordinator import X1Coordinator

if TYPE_CHECKING:
    from . import X1ConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: X1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        X1Number(entry.runtime_data, row) for row in CONTROLS if row.platform == "number"
    )


class X1Number(X1Control, NumberEntity):
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: X1Coordinator, description: Control) -> None:
        super().__init__(coordinator, description)
        self._attr_native_min_value = description.minimum
        self._attr_native_max_value = description.maximum
        self._attr_native_step = description.step
        self._attr_native_unit_of_measurement = description.unit

    @property
    def native_value(self) -> float | None:
        return self._control_value

    async def async_set_native_value(self, value: float) -> None:
        await self.write(value)
