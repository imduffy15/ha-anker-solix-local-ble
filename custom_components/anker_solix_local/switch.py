"""Device switches, state taken only from readback."""
from homeassistant.components.switch import SwitchEntity
from .controls import CONTROLS, X1Control

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(X1Switch(entry.runtime_data, row) for row in CONTROLS if row.platform == "switch")

class X1Switch(X1Control, SwitchEntity):
    @property
    def is_on(self):
        return self.value

    async def async_turn_on(self, **kwargs):
        await self.write(True)

    async def async_turn_off(self, **kwargs):
        await self.write(False)
