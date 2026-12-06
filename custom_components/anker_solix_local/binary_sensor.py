"""An explicit live measurement validity signal."""
from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([X1Available(entry.runtime_data)])

class X1Available(CoordinatorEntity, BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Telemetry available"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_should_poll = False

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.unique_id}_available"
        self._attr_device_info = DeviceInfo(identifiers={("anker_solix_local", coordinator.entry.unique_id)})

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.last_update_success
