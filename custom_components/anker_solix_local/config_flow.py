"""Config and options flows for Anker SOLIX Local BLE."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import aiohttp_client, selector

from .ble.protocol import SERVICE_UUID
from .cloud_auth import (
    CannotConnectError,
    CaptchaRequiredError,
    InvalidAuthError,
    async_fetch_user_id,
)

DOMAIN = "anker_solix_local"
_ADVERTISEMENT_UUID = "0000ff09-0000-1000-8000-00805f9b34fb"


def _proxy_selector(hass) -> selector.SelectSelector | type[str]:
    options = [
        selector.SelectOptionDict(value="", label="Automatic (let Home Assistant choose)")
    ]
    seen = set()
    for scanner in bluetooth.async_current_scanners(hass):
        if not getattr(scanner, "connectable", True):
            continue
        source = str(scanner.source).upper()
        if source in seen:
            continue
        seen.add(source)
        name = getattr(scanner, "name", "") or source
        label = f"{name} ({source})" if name != source else source
        options.append(selector.SelectOptionDict(value=source, label=label))
    if len(options) == 1:
        return str
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            custom_value=True,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self):
        self._user_id: str | None = None

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=["cloud_login", "manual"])

    async def async_step_cloud_login(self, user_input=None):
        errors = {}
        default_country = (self.hass.config.country or "IE").upper()
        if user_input is not None:
            session = aiohttp_client.async_get_clientsession(self.hass)
            try:
                self._user_id = await async_fetch_user_id(
                    session,
                    user_input["email"],
                    user_input["password"],
                    user_input["country"],
                )
            except InvalidAuthError:
                errors["base"] = "invalid_auth"
            except CaptchaRequiredError:
                errors["base"] = "captcha_required"
            except CannotConnectError:
                errors["base"] = "cannot_connect"
            else:
                return await self.async_step_device()
        return self.async_show_form(
            step_id="cloud_login",
            errors=errors,
            data_schema=vol.Schema({
                vol.Required("email"): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.EMAIL)
                ),
                vol.Required("password"): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Required("country", default=default_country): selector.TextSelector(),
            }),
        )

    async def async_step_manual(self, user_input=None):
        errors = {}
        if user_input is not None:
            user_id = user_input["user_id"].strip()
            if not user_id:
                errors["base"] = "invalid_user_id"
            else:
                self._user_id = user_id
                return await self.async_step_device()
        return self.async_show_form(
            step_id="manual",
            errors=errors,
            data_schema=vol.Schema({
                vol.Required("user_id"): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }),
        )

    def _discovered_devices(self) -> list[selector.SelectOptionDict]:
        options = []
        seen = set()
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            uuids = {u.lower() for u in (info.service_uuids or ())}
            name = info.name or ""
            if (
                _ADVERTISEMENT_UUID not in uuids
                and SERVICE_UUID not in uuids
                and not name.upper().startswith("AK")
            ):
                continue
            addr = info.address.upper()
            if addr in seen:
                continue
            seen.add(addr)
            label = f"{name} ({addr})" if name and name != addr else addr
            options.append(selector.SelectOptionDict(value=addr, label=label))
        return options

    async def async_step_device(self, user_input=None):
        errors = {}
        if user_input is not None:
            address = user_input["address"].upper().strip()
            proxy_source = user_input.get("proxy_source", "").upper().strip()
            if not address:
                errors["base"] = "invalid_address"
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Anker X1 BLE",
                    data={
                        "address": address,
                        "user_id": self._user_id,
                        "proxy_source": proxy_source,
                    },
                )

        devices = self._discovered_devices()
        address_field = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=devices,
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
            if devices
            else str
        )
        return self.async_show_form(
            step_id="device",
            errors=errors,
            data_schema=vol.Schema({
                vol.Required("address"): address_field,
                vol.Optional("proxy_source", default=""): _proxy_selector(self.hass),
            }),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        return self.async_show_menu(
            step_id="init", menu_options=["battery_direction", "bluetooth_proxy", "wifi"]
        )

    async def async_step_bluetooth_proxy(self, user_input=None):
        if user_input is not None:
            proxy_source = user_input.get("proxy_source", "").upper().strip()
            return self.async_create_entry(
                title="", data={**self.config_entry.options, "proxy_source": proxy_source}
            )
        current = self.config_entry.options.get(
            "proxy_source", self.config_entry.data.get("proxy_source", "")
        )
        return self.async_show_form(
            step_id="bluetooth_proxy",
            data_schema=vol.Schema({
                vol.Optional("proxy_source", default=current): _proxy_selector(self.hass),
            }),
        )

    async def async_step_battery_direction(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data={**self.config_entry.options, **user_input})
        return self.async_show_form(
            step_id="battery_direction",
            data_schema=vol.Schema({
                vol.Required(
                    "battery_sign", default=self.config_entry.options.get("battery_sign", 0)
                ): vol.In({
                    0: "Unverified",
                    1: "Device positive means charging",
                    -1: "Device positive means discharging",
                }),
            }),
        )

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
        return self.async_show_form(
            step_id="wifi",
            errors=errors,
            data_schema=vol.Schema({
                vol.Required("ssid"): selector.TextSelector(),
                vol.Required("password"): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }),
        )
