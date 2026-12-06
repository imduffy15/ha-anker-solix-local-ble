"""Device switches, state taken only from verified readback."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controls import CONTROLS
from .entity import X1ControlEntity

if TYPE_CHECKING:
    from . import X1ConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: X1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        X1Switch(entry.runtime_data, row) for row in CONTROLS if row.platform == "switch"
    )


class X1Switch(X1ControlEntity, SwitchEntity):
    """Boolean X1 configuration switch."""

    @property
    def is_on(self) -> bool | None:
        value = self._control_value
        return value if isinstance(value, bool) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.write(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.write(False)
