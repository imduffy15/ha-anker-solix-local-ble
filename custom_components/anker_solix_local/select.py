"""Mode selections and coupled country/profile/timezone configuration."""
from datetime import datetime, timezone
from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .ble.properties import Property
from .controls import CONTROLS, X1Control
from .grid_profiles import GRID_PROFILES
from .timezone import timezone_names, timezone_settings

async def async_setup_entry(hass, entry, async_add_entities):
    zones = await hass.async_add_executor_job(timezone_names)
    async_add_entities([
        *(X1Select(entry.runtime_data, row) for row in CONTROLS if row.platform == "select"),
        X1ConfigurationSelect(entry.runtime_data, "grid_profile", "Country and grid profile", list(GRID_PROFILES)),
        X1ConfigurationSelect(entry.runtime_data, "time_zone_setting", "Timezone", zones),
    ])

class X1Select(X1Control, SelectEntity):
    def __init__(self, coordinator, description):
        super().__init__(coordinator, description)
        self._attr_options = [label for _, label in description.options]

    @property
    def current_option(self):
        return self.value

    async def async_select_option(self, option):
        await self.write(option)

class X1ConfigurationSelect(CoordinatorEntity, SelectEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key, name, options):
        super().__init__(coordinator)
        self.key = key
        self._attr_name = name
        self._attr_icon = "mdi:transmission-tower" if key == "grid_profile" else "mdi:map-clock"
        self._attr_options = options
        self._attr_unique_id = f"{coordinator.entry.unique_id}_control_{key}"
        self._attr_device_info = DeviceInfo(identifiers={("anker_solix_local", coordinator.entry.unique_id)})

    @property
    def current_option(self):
        data = self.coordinator.data
        fields = data.get("diagnostics", {})
        if self.key == "time_zone_setting":
            value = fields.get(self.key, {}).get("value")
            return value if value in self.options else None
        values = {"profile": data.get("grid_profile_code"),
                  "country": fields.get("country", {}).get("value"),
                  "region": fields.get("region_spec", {}).get("value")}
        return next((label for label, row in GRID_PROFILES.items() if values == row), None)

    @property
    def available(self):
        if not super().available or self.coordinator.control_busy or self.current_option is None:
            return False
        data = self.coordinator.data
        fields = data.get("diagnostics", {})
        keys = ("country", "region_spec") if self.key == "grid_profile" else ("time_zone_setting", "posix")
        now = datetime.now(timezone.utc)
        for key in keys:
            stamp = fields.get(key, {}).get("read_at")
            if stamp is None or (now - stamp).total_seconds() > 600:
                return False
        stamp = data.get("grid_profile_read_at")
        return self.key != "grid_profile" or (stamp is not None and (now - stamp).total_seconds() <= 90)

    async def async_select_option(self, option):
        if option not in self.options:
            raise HomeAssistantError("Unsupported option")
        if self.key == "time_zone_setting":
            settings = await self.hass.async_add_executor_job(timezone_settings, option)
        else:
            row = GRID_PROFILES[option]
            # Catalogue is restricted to EU hardware. Do not infer compatibility
            # with different regional hardware from a global list of codes.
            current_region = self.coordinator.data.get("diagnostics", {}).get("region_spec", {}).get("value")
            if current_region != row["region"]:
                raise HomeAssistantError("Grid profile is for a different hardware region")
            settings = {
                "region_spec": (Property(0x0208, 1), row["region"]),
                "country": (Property(0x0209, 1), row["country"]),
                "grid_profile": (Property(0x0A0C, 1), row["profile"]),
            }
        await self.coordinator.async_write_settings(settings)
