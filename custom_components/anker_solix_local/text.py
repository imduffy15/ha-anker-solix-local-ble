"""Validated Modbus IPv4 configuration; no credential entities."""
from homeassistant.components.text import TextEntity
from .controls import CONTROLS, X1Control

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(X1Text(entry.runtime_data, row) for row in CONTROLS if row.platform == "text")

class X1Text(X1Control, TextEntity):
    _attr_native_min = 7
    _attr_native_max = 15

    @property
    def native_value(self):
        return self.value

    async def async_set_value(self, value):
        await self.write(value)
