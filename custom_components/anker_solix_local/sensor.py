"""Sensor entities for Anker SOLIX X1 telemetry, electrical, and diagnostics."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import STALE_SECONDS
from .controls import REDUNDANT_SENSOR_KEYS
from .coordinator import X1Coordinator, X1State
from .entity import X1Entity
from .fields import FIELD_LIST, Field
from .grid_profiles import country_name, profile_info

if TYPE_CHECKING:
    from . import X1ConfigEntry


@dataclass(frozen=True, kw_only=True)
class X1SensorDescription(SensorEntityDescription):
    """Declarative sensor specification reading directly from typed ``X1State``."""

    value_fn: Callable[[X1State], Any]
    available_fn: Callable[[X1Coordinator], bool] | None = None
    attrs_fn: Callable[[X1Coordinator], dict[str, Any] | None] | None = None


def _always_available(_coordinator: X1Coordinator) -> bool:
    return True


def _electrical_available(coordinator: X1Coordinator) -> bool:
    return coordinator.electrical_fresh()


def _wifi_available(coordinator: X1Coordinator) -> bool:
    return coordinator.wifi_fresh()


def _electrical_attrs(measurement_point: str, *, raw_current: bool = False) -> dict[str, Any]:
    attrs: dict[str, Any] = {
        "source": "Inverter BLE device-card query 0x0132, A5102 PCS",
        "measurement_point": measurement_point,
    }
    if raw_current:
        attrs["sign_convention"] = "Device raw; direction not independently verified"
    return attrs


def _battery_attrs(coordinator: X1Coordinator, *, derived: bool) -> dict[str, Any]:
    state = coordinator.data
    return {
        "sample_received_at": (
            state.battery_sample_at.isoformat() if state.battery_sample_at else None
        ),
        "sign_convention": (
            "positive charging, negative discharging (derived from unsigned power flows)"
            if derived
            else "device raw register 0x003A"
        ),
        "proxy_source": state.proxy_source,
        "rssi_at_connect": state.rssi_at_connect,
        "stale_after_seconds": STALE_SECONDS,
    }


def _power(
    key: str,
    value_fn: Callable[[X1State], Any],
    *,
    category: EntityCategory | None = None,
    enabled_default: bool = True,
    attrs_fn: Callable[[X1Coordinator], dict[str, Any] | None] | None = None,
) -> X1SensorDescription:
    return X1SensorDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=category,
        entity_registry_enabled_default=enabled_default,
        value_fn=value_fn,
        attrs_fn=attrs_fn,
    )


SENSOR_DESCRIPTIONS: tuple[X1SensorDescription, ...] = (
    # Core battery, solar, grid, and load telemetry.
    X1SensorDescription(
        key="soc_percent",
        translation_key="soc_percent",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda s: s.readings.soc_percent if s.readings else None,
    ),
    _power("solar_power_w", lambda s: s.readings.solar_power_w if s.readings else None),
    _power("load_power_w", lambda s: s.readings.load_power_w if s.readings else None),
    _power(
        "battery_power",
        lambda s: s.readings.battery_net_power if s.readings else None,
        attrs_fn=lambda c: _battery_attrs(c, derived=True),
    ),
    _power(
        "battery_charge_power",
        lambda s: s.readings.battery_charge_power if s.readings else None,
    ),
    _power(
        "battery_discharge_power",
        lambda s: s.readings.battery_discharge_power if s.readings else None,
    ),
    _power(
        "grid_import_power",
        lambda s: s.readings.grid_import_power if s.readings else None,
    ),
    _power(
        "grid_export_power",
        lambda s: s.readings.grid_export_power if s.readings else None,
    ),
    # 11 unsigned directional power flows.
    _power(
        "solar_to_load_power",
        lambda s: s.readings.solar_to_load_power if s.readings else None,
    ),
    _power(
        "solar_to_battery_power",
        lambda s: s.readings.solar_to_battery_power if s.readings else None,
    ),
    _power(
        "solar_to_grid_power",
        lambda s: s.readings.solar_to_grid_power if s.readings else None,
    ),
    _power(
        "battery_to_load_power",
        lambda s: s.readings.battery_to_load_power if s.readings else None,
    ),
    _power(
        "battery_to_grid_power",
        lambda s: s.readings.battery_to_grid_power if s.readings else None,
    ),
    _power(
        "grid_to_battery_power",
        lambda s: s.readings.grid_to_battery_power if s.readings else None,
    ),
    _power(
        "grid_to_load_power",
        lambda s: s.readings.grid_to_load_power if s.readings else None,
    ),
    _power(
        "ev_charger_power",
        lambda s: s.readings.ev_charger_power if s.readings else None,
    ),
    _power(
        "solar_to_ev_charger_power",
        lambda s: s.readings.solar_to_ev_charger_power if s.readings else None,
    ),
    _power(
        "grid_to_ev_charger_power",
        lambda s: s.readings.grid_to_ev_charger_power if s.readings else None,
    ),
    _power(
        "battery_to_ev_charger_power",
        lambda s: s.readings.battery_to_ev_charger_power if s.readings else None,
    ),
    # Device-reported energy counters (no state_class until reset/scaling verified).
    X1SensorDescription(
        key="solar_energy_today_wh",
        translation_key="solar_energy_today_wh",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        suggested_display_precision=0,
        value_fn=lambda s: s.readings.solar_energy_today_wh if s.readings else None,
    ),
    X1SensorDescription(
        key="solar_energy_total_wh",
        translation_key="solar_energy_total_wh",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        suggested_display_precision=0,
        value_fn=lambda s: s.readings.solar_energy_total_wh if s.readings else None,
    ),
    # A5102 PCS electrical sensors.
    X1SensorDescription(
        key="inverter_ac_voltage",
        translation_key="inverter_ac_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda s: s.electrical.inverter_ac_voltage if s.electrical else None,
        available_fn=_electrical_available,
        attrs_fn=lambda _c: _electrical_attrs("Inverter AC terminal"),
    ),
    X1SensorDescription(
        key="inverter_ac_current_raw",
        translation_key="inverter_ac_current_raw",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda s: s.electrical.inverter_ac_current_raw if s.electrical else None,
        available_fn=_electrical_available,
        attrs_fn=lambda _c: _electrical_attrs("Inverter AC terminal", raw_current=True),
    ),
    X1SensorDescription(
        key="pv1_voltage",
        translation_key="pv1_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda s: s.electrical.pv1_voltage if s.electrical else None,
        available_fn=_electrical_available,
        attrs_fn=lambda _c: _electrical_attrs("Solar MPPT input"),
    ),
    X1SensorDescription(
        key="pv1_current",
        translation_key="pv1_current",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda s: s.electrical.pv1_current if s.electrical else None,
        available_fn=_electrical_available,
        attrs_fn=lambda _c: _electrical_attrs("Solar MPPT input"),
    ),
    X1SensorDescription(
        key="pv2_voltage",
        translation_key="pv2_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda s: s.electrical.pv2_voltage if s.electrical else None,
        available_fn=_electrical_available,
        attrs_fn=lambda _c: _electrical_attrs("Solar MPPT input"),
    ),
    X1SensorDescription(
        key="pv2_current",
        translation_key="pv2_current",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda s: s.electrical.pv2_current if s.electrical else None,
        available_fn=_electrical_available,
        attrs_fn=lambda _c: _electrical_attrs("Solar MPPT input"),
    ),
    # Diagnostic raw power registers (disabled by default; sign-exact sensors above).
    _power(
        "battery_power_raw",
        lambda s: s.readings.battery_power_w if s.readings else None,
        category=EntityCategory.DIAGNOSTIC,
        enabled_default=False,
        attrs_fn=lambda c: _battery_attrs(c, derived=False),
    ),
    _power(
        "grid_power_w",
        lambda s: s.readings.grid_power_w if s.readings else None,
        category=EntityCategory.DIAGNOSTIC,
        enabled_default=False,
    ),
    # Coordinator health, network, and timestamp diagnostics.
    X1SensorDescription(
        key="wifi_ssid",
        translation_key="wifi_ssid",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.wifi_ssid,
        available_fn=_wifi_available,
    ),
    X1SensorDescription(
        key="rssi_at_connect",
        translation_key="rssi_at_connect",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.rssi_at_connect,
    ),
    X1SensorDescription(
        key="battery_sample_time",
        translation_key="battery_sample_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.battery_sample_at,
        available_fn=_always_available,
    ),
    X1SensorDescription(
        key="voltage_sample_time",
        translation_key="voltage_sample_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.electrical_read_at,
        available_fn=_always_available,
    ),
    X1SensorDescription(
        key="sample_count",
        translation_key="sample_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.sample_count,
        available_fn=_always_available,
    ),
    X1SensorDescription(
        key="connection_count",
        translation_key="connection_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.connection_count,
        available_fn=_always_available,
    ),
    X1SensorDescription(
        key="failure_count",
        translation_key="failure_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.failure_count,
        available_fn=_always_available,
    ),
)

DIAGNOSTIC_FIELDS: tuple[Field, ...] = tuple(
    item for item in FIELD_LIST if item.key not in REDUNDANT_SENSOR_KEYS
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: X1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(X1Sensor(coordinator, desc) for desc in SENSOR_DESCRIPTIONS)
    async_add_entities(X1FieldSensor(coordinator, field) for field in DIAGNOSTIC_FIELDS)

    known_packs: set[str] = set()

    def discover_packs() -> None:
        if not coordinator.running:
            return
        electrical = coordinator.data.electrical
        if electrical is None:
            return
        added: list[X1PackSensor] = []
        for pack in electrical.packs:
            if pack.serial in known_packs:
                continue
            known_packs.add(pack.serial)
            added.append(X1PackSensor(coordinator, pack.serial, current=False))
            added.append(X1PackSensor(coordinator, pack.serial, current=True))
        if added:
            async_add_entities(added)

    entry.async_on_unload(coordinator.async_add_listener(discover_packs))
    discover_packs()


class X1Sensor(X1Entity, SensorEntity):
    """Telemetry, electrical, or coordinator-health sensor."""

    entity_description: X1SensorDescription

    def __init__(self, coordinator: X1Coordinator, description: X1SensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        if self.entity_description.available_fn is not None:
            if not self.entity_description.available_fn(self.coordinator):
                return False
        elif not super().available:
            return False
        return self.native_value is not None

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator)


class X1PackSensor(X1Entity, SensorEntity):
    """Per-battery-pack voltage or current sensor keyed stably by pack serial."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: X1Coordinator, serial: str, *, current: bool) -> None:
        suffix = "current_raw" if current else "voltage"
        super().__init__(coordinator, f"pack_{serial.lower()}_{suffix}")
        self._serial = serial
        self._current = current
        self._attr_translation_key = "pack_current_raw" if current else "pack_voltage"
        self._attr_translation_placeholders = {"pack_id": serial[-4:].upper()}
        self._attr_native_unit_of_measurement = (
            UnitOfElectricCurrent.AMPERE if current else UnitOfElectricPotential.VOLT
        )
        self._attr_device_class = (
            SensorDeviceClass.CURRENT if current else SensorDeviceClass.VOLTAGE
        )
        self._attr_suggested_display_precision = 2 if current else 1

    @property
    def available(self) -> bool:
        return self.coordinator.electrical_fresh() and self.native_value is not None

    @property
    def native_value(self) -> float | None:
        electrical = self.coordinator.data.electrical
        if electrical is None:
            return None
        for pack in electrical.packs:
            if pack.serial == self._serial:
                return pack.current_raw_a if self._current else pack.voltage_v
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return _electrical_attrs("Battery pack", raw_current=self._current)


class X1FieldSensor(X1Entity, SensorEntity):
    """Read-only diagnostic status or register sensor."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: X1Coordinator, field: Field) -> None:
        super().__init__(coordinator, field.key)
        self.field = field
        self._attr_translation_key = field.key
        self._attr_entity_registry_enabled_default = field.sensor_enabled

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.coordinator.watch_field(self.field.key)

    async def async_will_remove_from_hass(self) -> None:
        self.coordinator.unwatch_field(self.field.key)
        await super().async_will_remove_from_hass()

    @property
    def available(self) -> bool:
        return self.coordinator.field_fresh(self.field.key) and self.native_value is not None

    @property
    def native_value(self) -> Any:
        sample = self.coordinator.field_sample(self.field.key)
        if sample is None or sample.value is None:
            return None
        value = sample.value
        if self.field.key == "grid_profile" and isinstance(value, int):
            country_sample = self.coordinator.field_sample("country")
            country_code = (
                country_sample.value
                if country_sample is not None and isinstance(country_sample.value, int)
                else None
            )
            profile, _ = profile_info(value, country_code)
            return profile or f"Unknown profile ({value})"
        if self.field.key == "country" and isinstance(value, int):
            return country_name(value) or f"Country code {value}"
        if isinstance(value, str) and len(value) > 255:
            return "Available"
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sample = self.coordinator.field_sample(self.field.key)
        read_at = sample.read_at if sample is not None else None
        raw_value = sample.value if sample is not None else None
        attrs: dict[str, Any] = {
            "device_value": raw_value,
            "property": f"0x{self.field.code:04X}",
            "data_type": self.field.data_type,
            "mode": self.field.mode,
            "poll_interval_seconds": self.field.interval,
            "last_read": read_at.isoformat() if read_at else None,
        }
        if self.field.key == "grid_profile" and isinstance(raw_value, int):
            country_sample = self.coordinator.field_sample("country")
            country_code = (
                country_sample.value
                if country_sample is not None and isinstance(country_sample.value, int)
                else None
            )
            _, country = profile_info(raw_value, country_code)
            attrs["profile_code"] = raw_value
            attrs["country"] = country
        return attrs
