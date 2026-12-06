"""Local readings retain their last successful value during BLE interruptions."""
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass, SensorStateClass
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from datetime import datetime, timezone
from .ble.voltage import VOLTAGE_KEYS, CURRENT_KEYS
from .diagnostics import FIELD_DEFINITIONS, FIELDS, display_field
from .grid_profiles import profile_info
from homeassistant.helpers.update_coordinator import CoordinatorEntity

DOMAIN = "anker_solix_local"
DESCRIPTIONS = [
    ("wifi_ssid", "Wi-Fi SSID", None, None),
    ("rssi_at_connect", "BLE RSSI at connection", "dBm", SensorDeviceClass.SIGNAL_STRENGTH),
    ("sample_count", "BLE sample count", None, None),
    ("solar_to_load_power", "Solar to load power", "W", SensorDeviceClass.POWER),
    ("solar_to_battery_power", "Solar to battery power", "W", SensorDeviceClass.POWER),
    ("solar_to_grid_power", "Solar to grid power", "W", SensorDeviceClass.POWER),
    ("battery_to_load_power", "Battery to load power", "W", SensorDeviceClass.POWER),
    ("battery_to_grid_power", "Battery to grid power", "W", SensorDeviceClass.POWER),
    ("grid_to_battery_power", "Grid to battery power", "W", SensorDeviceClass.POWER),
    ("grid_to_load_power", "Grid to load power", "W", SensorDeviceClass.POWER),
    ("ev_charger_power", "Ev charger power", "W", SensorDeviceClass.POWER),
    ("solar_to_ev_charger_power", "Solar to ev charger power", "W", SensorDeviceClass.POWER),
    ("grid_to_ev_charger_power", "Grid to ev charger power", "W", SensorDeviceClass.POWER),
    ("battery_to_ev_charger_power", "Battery to ev charger power", "W", SensorDeviceClass.POWER),

    ("inverter_ac_current_raw", "Inverter AC current raw", "A", SensorDeviceClass.CURRENT),
    ("pv1_current", "PV1 current", "A", SensorDeviceClass.CURRENT),
    ("pv2_current", "PV2 current", "A", SensorDeviceClass.CURRENT),
    ("voltage_sample_time", "Electrical sample time", None, SensorDeviceClass.TIMESTAMP),
    ("connection_count", "BLE connection count", None, None),
    ("failure_count", "BLE failure count", None, None),
    ("inverter_ac_voltage", "Inverter AC voltage", "V", SensorDeviceClass.VOLTAGE),
    ("pv1_voltage", "PV1 voltage", "V", SensorDeviceClass.VOLTAGE),
    ("pv2_voltage", "PV2 voltage", "V", SensorDeviceClass.VOLTAGE),
    ("grid_profile", "Grid profile", None, None),
    ("battery_power_raw", "Battery power raw", "W", SensorDeviceClass.POWER),
    ("battery_power", "Battery power", "W", SensorDeviceClass.POWER),
    ("battery_sample_time", "Battery sample time", None, SensorDeviceClass.TIMESTAMP),
    ("soc_percent", "Battery level", "%", SensorDeviceClass.BATTERY),
    ("solar_power_w", "Solar power", "W", SensorDeviceClass.POWER),
    ("grid_power_w", "Grid power raw", "W", SensorDeviceClass.POWER),
    ("load_power_w", "Load power", "W", SensorDeviceClass.POWER),
    ("solar_energy_today_wh", "Solar energy today", "Wh", SensorDeviceClass.ENERGY),
    ("solar_energy_total_wh", "Solar energy total", "Wh", SensorDeviceClass.ENERGY),
]

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    async_add_entities(X1Sensor(coordinator, *desc) for desc in DESCRIPTIONS)
    async_add_entities(X1Diagnostic(coordinator, row) for row in FIELD_DEFINITIONS)
    known = set()
    def discover_packs():
        added = []
        for key in coordinator.data:
            if not key.startswith("pack_") or key in known:
                continue
            current = key.endswith("_current_raw")
            serial = key.split("_")[1]
            added.append(X1Sensor(coordinator, key,
                f"Battery {serial[-4:].upper()} {'current raw' if current else 'voltage'}",
                "A" if current else "V",
                SensorDeviceClass.CURRENT if current else SensorDeviceClass.VOLTAGE))
            known.add(key)
        if added:
            async_add_entities(added)
    entry.async_on_unload(coordinator.async_add_listener(discover_packs))
    discover_packs()

_ICONS = {
    "grid_profile": "mdi:transmission-tower",
    "wifi_ssid": "mdi:wifi",
    "sample_count": "mdi:counter",
    "connection_count": "mdi:bluetooth-connect",
    "failure_count": "mdi:alert-circle-outline",
}


class X1Sensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator, key, name, unit, device_class):
        super().__init__(coordinator)
        self.key = key
        self._last_known_value = None
        self._last_known_attributes = {}
        if key in ("grid_profile", "wifi_ssid", "rssi_at_connect", "sample_count", "connection_count", "failure_count"):
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if icon := _ICONS.get(key):
            self._attr_icon = icon
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.entry.unique_id}_{key}"
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        if device_class in (SensorDeviceClass.POWER, SensorDeviceClass.BATTERY, SensorDeviceClass.VOLTAGE, SensorDeviceClass.CURRENT):
            self._attr_state_class = SensorStateClass.MEASUREMENT
        # Energy counter reset/scaling validation is pending, so no Energy
        # dashboard state_class is advertised yet.
        self._attr_suggested_display_precision = (
            None if unit is None else 2 if unit == "A" else 1 if unit in ("%", "V") else 0
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.unique_id)}, name="Anker X1 BLE",
            manufacturer="Anker", model="SOLIX X1",
        )

    @property
    def telemetry_fresh(self):
        if self.key == "wifi_ssid":
            read_at = self.coordinator.data.get("wifi_read_at")
            if read_at is None or (datetime.now(timezone.utc) - read_at).total_seconds() > 600:
                return False
        if self.key in VOLTAGE_KEYS + CURRENT_KEYS or self.key.startswith("pack_"):
            read_at = self.coordinator.data.get("voltage_sample_time")
            if read_at is None or (datetime.now(timezone.utc) - read_at).total_seconds() >= 20:
                return False
        if self.key == "grid_profile":
            read_at = self.coordinator.data.get("grid_profile_read_at")
            if read_at is None or (datetime.now(timezone.utc) - read_at).total_seconds() > 90:
                return False
        return super().available and self._current_native_value is not None

    @property
    def available(self):
        # No invented startup value; cache lasts for this loaded entity's lifetime.
        return self.native_value is not None

    @property
    def native_value(self):
        if self.telemetry_fresh:
            self._last_known_value = self._current_native_value
            self._last_known_attributes = dict(self._measurement_attributes or {})
        return self._last_known_value

    @property
    def extra_state_attributes(self):
        # Reading native_value captures matching metadata before it is published.
        value = self.native_value
        return {
            **self._last_known_attributes,
            "telemetry_fresh": self.telemetry_fresh,
            "value_retained": value is not None and not self.telemetry_fresh,
        }

    @property
    def _current_native_value(self):
        data = self.coordinator.data
        if self.key == "grid_profile":
            code = data.get("grid_profile_code")
            if code is None:
                return None
            country_code = data.get("diagnostics", {}).get("country", {}).get("value")
            profile, _ = profile_info(code, country_code)
            return profile or f"Unknown profile ({code})"
        if self.key in ("battery_power_raw", "battery_power"):
            value = data.get("battery_power_w")
            sign = self.coordinator.entry.options.get("battery_sign", 0)
            if self.key == "battery_power":
                return value * sign if value is not None and sign in (-1, 1) else None
            return value
        return data.get(self.key)

    @property
    def _measurement_attributes(self):
        if self.key in VOLTAGE_KEYS + CURRENT_KEYS or self.key.startswith("pack_"):
            return {"source": "Inverter BLE device-card query 0x0132, A5102 PCS",
                    "measurement_point": "Battery pack" if self.key.startswith("pack_") else "Inverter AC terminal" if self.key.startswith("inverter_ac") else "Solar MPPT input",
                    "sign_convention": "Device raw; direction not independently verified" if self.key.endswith("current_raw") else None}
        if self.key == "grid_profile":
            data = self.coordinator.data
            read_at = data.get("grid_profile_read_at")
            country_code = data.get("diagnostics", {}).get("country", {}).get("value")
            _, country = profile_info(data.get("grid_profile_code"), country_code)
            return {
                "profile_code": data.get("grid_profile_code"),
                "country": country,
                "last_read": read_at.isoformat() if read_at else None,
                "poll_interval_seconds": 60,
                "source": "Inverter BLE property 0x0A0C; Anker country catalogue mapping",
            }
        if self.key not in ("battery_power", "battery_power_raw", "battery_sample_time"):
            return None
        c = self.coordinator
        timestamp = c.data.get("battery_sample_time")
        return {
            "sample_received_at": timestamp.isoformat() if timestamp else None,
            "timestamp_basis": "receipt of a successful battery property response; device sample time unavailable",
            "device_measurement_age": "unknown; polling does not prove internal refresh cadence",
            "battery_sign_verified": c.entry.options.get("battery_sign", 0) in (-1, 1),
            "sign_convention": "positive charging, negative discharging" if self.key == "battery_power" else "device raw; validate direction",
            "proxy_source": c.source, "rssi_at_connect": c.rssi,
            "sample_count": c.data.get("sample_count", 0),
            "connection_count": c.connection_count, "failure_count": c.failure_count,
            "stale_after_seconds": 20,
        }


class X1Diagnostic(X1Sensor):
    """Device-reported configuration/status; unknown codes remain raw."""
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, row):
        key, label, *_ = row
        super().__init__(coordinator, key, label,
                         "%" if key == "battery_reserve" else None, None)

    @property
    def telemetry_fresh(self):
        item = self.coordinator.data.get("diagnostics", {}).get(self.key, {})
        read_at = item.get("read_at")
        return (self.coordinator.last_update_success and read_at is not None
                and (datetime.now(timezone.utc) - read_at).total_seconds() <= max(90, FIELDS[self.key][5] * 2)
                and item.get("value") is not None)

    @property
    def _current_native_value(self):
        return display_field(self.key, self.coordinator.data.get("diagnostics", {}).get(self.key, {}).get("value"))

    @property
    def _measurement_attributes(self):
        item = self.coordinator.data.get("diagnostics", {}).get(self.key, {})
        _, _, code, kind, mode, interval = FIELDS[self.key]
        read_at = item.get("read_at")
        return {"device_value": item.get("value"), "property": f"0x{code:04X}",
                "data_type": kind, "mode": mode, "poll_interval_seconds": interval,
                "last_read": read_at.isoformat() if read_at else None,
                "source": "Inverter Bluetooth read", "writable": False}
