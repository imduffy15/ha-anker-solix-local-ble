"""Live BLE telemetry connectivity binary sensor."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import X1Coordinator
from .entity import X1Entity

if TYPE_CHECKING:
    from . import X1ConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: X1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([X1Available(entry.runtime_data)])


class X1Available(X1Entity, BinarySensorEntity):
    """Explicit live measurement validity signal."""

    _attr_translation_key = "telemetry_available"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: X1Coordinator) -> None:
        super().__init__(coordinator, "available")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self.coordinator.data
        return {
            "proxy_source": state.proxy_source,
            "rssi_at_connect": state.rssi_at_connect,
            "connection_count": state.connection_count,
            "failure_count": state.failure_count,
            "sample_count": state.sample_count,
            "last_error": state.last_error,
            "read_duration_s": state.read_duration_s,
        }
