"""Mode selections and coupled country/grid-profile/timezone configuration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ble.properties import Property
from .controls import CONTROLS, Control
from .coordinator import X1Coordinator
from .entity import X1ControlEntity, X1Entity
from .fields import FIELDS
from .grid_profiles import GRID_PROFILES
from .timezone import timezone_names, timezone_settings

if TYPE_CHECKING:
    from . import X1ConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: X1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    zones = await hass.async_add_executor_job(timezone_names)
    async_add_entities(
        [
            *(X1Select(entry.runtime_data, row) for row in CONTROLS if row.platform == "select"),
            X1ConfigurationSelect(entry.runtime_data, "grid_profile", list(GRID_PROFILES)),
            X1ConfigurationSelect(entry.runtime_data, "time_zone_setting", zones),
        ]
    )


class X1Select(X1ControlEntity, SelectEntity):
    """Single-property select control."""

    def __init__(self, coordinator: X1Coordinator, description: Control) -> None:
        super().__init__(coordinator, description)
        self._attr_options = [label for _, label in description.options]

    @property
    def current_option(self) -> str | None:
        value = self._control_value
        return value if isinstance(value, str) else None

    async def async_select_option(self, option: str) -> None:
        await self.write(option)


class X1ConfigurationSelect(X1Entity, SelectEntity):
    """Coupled multi-property configuration select (EU grid profile or timezone)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: X1Coordinator, key: str, options: list[str]) -> None:
        super().__init__(coordinator, f"control_{key}")
        self.key = key
        self._attr_translation_key = key
        self._attr_options = options

    def _field_value(self, key: str) -> int | str | None:
        sample = self.coordinator.field_sample(key)
        return sample.value if sample is not None else None

    @property
    def current_option(self) -> str | None:
        if self.key == "time_zone_setting":
            value = self._field_value("time_zone_setting")
            return value if isinstance(value, str) and value in self.options else None
        values = {
            "profile": self._field_value("grid_profile"),
            "country": self._field_value("country"),
            "region": self._field_value("region_spec"),
        }
        return next((label for label, row in GRID_PROFILES.items() if values == row), None)

    @property
    def available(self) -> bool:
        if not super().available or self.coordinator.control_busy or self.current_option is None:
            return False
        required_keys = (
            ("grid_profile", "country", "region_spec")
            if self.key == "grid_profile"
            else ("time_zone_setting", "posix")
        )
        return all(self.coordinator.field_fresh(key) for key in required_keys)

    async def async_select_option(self, option: str) -> None:
        if option not in self.options:
            raise ServiceValidationError("Unsupported option")
        settings: dict[str, tuple[Property, int | bytes]]
        if self.key == "time_zone_setting":
            try:
                tz_settings = await self.hass.async_add_executor_job(timezone_settings, option)
            except ValueError as exc:
                raise ServiceValidationError(str(exc)) from exc
            settings = dict(tz_settings)
        else:
            row = GRID_PROFILES[option]
            # Catalogue is restricted to EU hardware; never guess compatibility
            # for a different hardware region.
            if self._field_value("region_spec") != row["region"]:
                raise ServiceValidationError("Grid profile is for a different hardware region")
            settings = {
                "region_spec": (FIELDS["region_spec"].prop, row["region"]),
                "country": (FIELDS["country"].prop, row["country"]),
                "grid_profile": (FIELDS["grid_profile"].prop, row["profile"]),
            }
        await self.coordinator.async_write_settings(settings)
