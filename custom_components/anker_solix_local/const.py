"""Constants for the Anker SOLIX Local BLE integration."""

from homeassistant.const import Platform

DOMAIN = "anker_solix_local"

PLATFORMS: tuple[Platform, ...] = (
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.SWITCH,
    Platform.TEXT,
)

MANUFACTURER = "Anker"
MODEL = "SOLIX X1"
DEFAULT_DEVICE_NAME = "Anker X1 BLE"

ADVERTISEMENT_UUID = "0000ff09-0000-1000-8000-00805f9b34fb"

CONF_ADDRESS = "address"
CONF_USER_ID = "user_id"
CONF_PROXY_SOURCE = "proxy_source"

POLL_SECONDS = 5
STALE_SECONDS = 20
WIFI_POLL_SECONDS = 300
AUTH_BACKOFF_SECONDS = 300
SECONDARY_BUDGET_SECONDS = 3.5
MAX_FIELDS_PER_CYCLE = 6
DISABLED_FIELD_POLL_SECONDS = 900
