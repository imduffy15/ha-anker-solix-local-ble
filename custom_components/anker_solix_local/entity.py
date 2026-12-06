"""Shared base entity classes for Anker SOLIX Local BLE."""

from __future__ import annotations

from typing import Any

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .controls import Control
from .coordinator import X1Coordinator, build_device_info


class X1Entity(CoordinatorEntity[X1Coordinator]):
    """Base entity bound to one Anker SOLIX X1 config entry."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator: X1Coordinator, unique_suffix: str) -> None:
        super().__init__(coordinator)
        unique_prefix = coordinator.entry.unique_id or coordinator.entry.entry_id
        self._attr_unique_id = f"{unique_prefix}_{unique_suffix}"
        self._attr_device_info = build_device_info(coordinator.entry)


class X1ControlEntity(X1Entity):
    """Base entity for verified single-property configuration controls."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: X1Coordinator, description: Control) -> None:
        super().__init__(coordinator, f"control_{description.key}")
        self.description = description
        self.key = description.key
        self._attr_translation_key = description.key

    @property
    def _control_value(self) -> Any:
        sample = self.coordinator.field_sample(self.key)
        return self.description.decode(sample.value if sample is not None else None)

    @property
    def available(self) -> bool:
        return (
            super().available
            and not self.coordinator.control_busy
            and self.coordinator.field_fresh(self.key)
            and self._control_value is not None
        )

    async def write(self, value: Any) -> None:
        try:
            raw = self.description.encode(value)
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        await self.coordinator.async_write_settings({self.key: (self.description.prop, raw)})
