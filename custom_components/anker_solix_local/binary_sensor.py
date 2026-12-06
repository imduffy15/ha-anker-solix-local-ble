"""An explicit live measurement validity signal."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import X1Coordinator, build_device_info

if TYPE_CHECKING:
    from . import X1ConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: X1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([X1Available(entry.runtime_data)])


class X1Available(CoordinatorEntity[X1Coordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Telemetry available"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_should_poll = False

    def __init__(self, coordinator: X1Coordinator) -> None:
        super().__init__(coordinator)
        unique_prefix = coordinator.entry.unique_id or coordinator.entry.entry_id
        self._attr_unique_id = f"{unique_prefix}_available"
        self._attr_device_info = build_device_info(coordinator.entry)

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        return {
            "proxy_source": c.source,
            "rssi_at_connect": c.rssi,
            "connection_count": c.connection_count,
            "failure_count": c.failure_count,
            "sample_count": c.sample_count,
            "last_error": c.last_error,
        }
