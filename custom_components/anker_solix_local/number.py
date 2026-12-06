"""Validated numeric configuration."""
from homeassistant.components.number import NumberEntity, NumberMode
from .controls import CONTROLS, X1Control

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(X1Number(entry.runtime_data, row) for row in CONTROLS if row.platform == "number")

class X1Number(X1Control, NumberEntity):
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, description):
        super().__init__(coordinator, description)
        self._attr_native_min_value = description.minimum
        self._attr_native_max_value = description.maximum
        self._attr_native_step = description.step
        self._attr_native_unit_of_measurement = description.unit

    @property
    def native_value(self):
        return self.value

    async def async_set_native_value(self, value):
        await self.write(value)
