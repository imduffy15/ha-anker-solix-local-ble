"""Configure telemetry and provision Wi-Fi without retaining credentials."""
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.exceptions import HomeAssistantError

DOMAIN = "anker_solix_local"

class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            user_input["address"] = user_input["address"].upper().strip()
            user_input["proxy_source"] = user_input.get("proxy_source", "").upper().strip()
            await self.async_set_unique_id(user_input["address"])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title="Anker X1 BLE", data=user_input)
        return self.async_show_form(step_id="user", data_schema=vol.Schema({
            vol.Required("address"): str,
            vol.Required("user_id"): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Optional("proxy_source", default=""): str,
        }))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlow()

class OptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        return self.async_show_menu(step_id="init", menu_options=["battery_direction", "wifi"])

    async def async_step_battery_direction(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data={**self.config_entry.options, **user_input})
        return self.async_show_form(step_id="battery_direction", data_schema=vol.Schema({
            vol.Required("battery_sign", default=self.config_entry.options.get("battery_sign", 0)):
                vol.In({0: "Unverified", 1: "Device positive means charging", -1: "Device positive means discharging"}),
        }))

    async def async_step_wifi(self, user_input=None):
        errors = {}
        if user_input is not None:
            coordinator = self.config_entry.runtime_data
            # Password lives only in this call, never in entity states/options,
            # service events, log messages or exception text.
            async def provision(client):
                return await client.configure_wifi(user_input["ssid"], user_input["password"])
            try:
                await coordinator.async_control(provision, timeout=30)
            except HomeAssistantError:
                errors["base"] = "wifi_outcome_unknown"
            else:
                coordinator.next_wifi_read = 0
                return self.async_abort(reason="wifi_submitted")
        return self.async_show_form(step_id="wifi", errors=errors, data_schema=vol.Schema({
            vol.Required("ssid"): selector.TextSelector(),
            vol.Required("password"): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        }))
