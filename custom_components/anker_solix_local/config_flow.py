"""Config, reauth, reconfigure, and options flows for Anker SOLIX Local BLE."""

from __future__ import annotations

import re
from typing import Any

from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import aiohttp_client, selector
import voluptuous as vol

from .ble.protocol import SERVICE_UUID
from .cloud_auth import (
    CannotConnectError,
    CaptchaRequiredError,
    InvalidAuthError,
    async_fetch_user_id,
)
from .const import (
    ADVERTISEMENT_UUID,
    CONF_ADDRESS,
    CONF_BATTERY_SIGN,
    CONF_PROXY_SOURCE,
    CONF_USER_ID,
    DEFAULT_DEVICE_NAME,
    DOMAIN,
)

_MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$|^[0-9A-Fa-f]{12}$")
_UUID_RE = re.compile(
    r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$"
)


def _normalize_ble_address(raw: str) -> str | None:
    """Validate and normalize a Bluetooth MAC address (or macOS CoreBluetooth UUID)."""
    cleaned = raw.strip()
    if _MAC_RE.fullmatch(cleaned):
        hex_only = cleaned.replace(":", "").replace("-", "").upper()
        return ":".join(hex_only[i : i + 2] for i in range(0, 12, 2))
    if _UUID_RE.fullmatch(cleaned):
        return cleaned.upper()
    return None


def _proxy_selector(hass: HomeAssistant) -> selector.SelectSelector | type[str]:
    options = [selector.SelectOptionDict(value="", label="Automatic (let Home Assistant choose)")]
    seen: set[str] = set()
    for scanner in bluetooth.async_current_scanners(hass):
        if not getattr(scanner, "connectable", True):
            continue
        source = str(scanner.source).strip().upper()
        if not source or source in seen:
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


def _cloud_login_schema(default_country: str) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required("email"): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.EMAIL)
            ),
            vol.Required("password"): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
            vol.Required("country", default=default_country): selector.TextSelector(),
        }
    )


def _manual_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_USER_ID): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
        }
    )


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle config, Bluetooth discovery, reauth, and reconfigure flows."""

    VERSION = 1

    def __init__(self) -> None:
        self._user_id: str | None = None
        self._discovered_address: str | None = None
        self._reauth_mode: bool = False
        self._reconfigure_mode: bool = False

    def _default_country(self) -> str:
        return (self.hass.config.country or "IE").upper()

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle discovery of an Anker SOLIX X1 via Bluetooth."""
        address = _normalize_ble_address(discovery_info.address)
        if address is None:
            return self.async_abort(reason="invalid_address")
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()
        self._discovered_address = address
        self.context["title_placeholders"] = {
            "name": discovery_info.name or address,
        }
        return await self.async_step_user()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["cloud_login", "manual"])

    async def _finish_credential_step(self, user_id: str) -> ConfigFlowResult:
        if self._reauth_mode:
            entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(
                entry,
                data_updates={CONF_USER_ID: user_id},
            )
        if self._reconfigure_mode:
            entry = self._get_reconfigure_entry()
            return self.async_update_reload_and_abort(
                entry,
                data_updates={CONF_USER_ID: user_id},
            )
        self._user_id = user_id
        return await self.async_step_device()

    async def async_step_cloud_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            session = aiohttp_client.async_get_clientsession(self.hass)
            try:
                user_id = await async_fetch_user_id(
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
                return await self._finish_credential_step(user_id)
        return self.async_show_form(
            step_id="cloud_login",
            errors=errors,
            data_schema=_cloud_login_schema(self._default_country()),
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_id = user_input[CONF_USER_ID].strip()
            if not user_id or len(user_id.encode("utf-8")) > 255:
                errors["base"] = "invalid_user_id"
            else:
                return await self._finish_credential_step(user_id)
        return self.async_show_form(
            step_id="manual",
            errors=errors,
            data_schema=_manual_schema(),
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle reauthentication when the inverter rejects user_id."""
        self._reauth_mode = True
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask how the user wants to provide their updated owner account ID."""
        return self.async_show_menu(
            step_id="reauth_confirm",
            menu_options=["cloud_login", "manual"],
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow reconfiguring Bluetooth device, proxy, or owner account ID."""
        self._reconfigure_mode = True
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=["reconfigure_device", "cloud_login", "manual"],
        )

    async def async_step_reconfigure_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update inverter Bluetooth address and/or pinned Bluetooth proxy."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            address = _normalize_ble_address(user_input[CONF_ADDRESS])
            proxy_source = user_input.get(CONF_PROXY_SOURCE, "").upper().strip()
            if address is None:
                errors["base"] = "invalid_address"
            else:
                if address != entry.unique_id:
                    await self.async_set_unique_id(address)
                    self._abort_if_unique_id_configured()
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=address,
                    data_updates={
                        CONF_ADDRESS: address,
                        CONF_PROXY_SOURCE: proxy_source,
                    },
                    options={**entry.options, CONF_PROXY_SOURCE: proxy_source},
                )

        current_address = entry.data.get(CONF_ADDRESS, "")
        current_proxy = entry.options.get(CONF_PROXY_SOURCE, entry.data.get(CONF_PROXY_SOURCE, ""))
        devices = self._discovered_devices()
        address_field: Any = (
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
            step_id="reconfigure_device",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS, default=current_address): address_field,
                    vol.Optional(CONF_PROXY_SOURCE, default=current_proxy): _proxy_selector(
                        self.hass
                    ),
                }
            ),
        )

    def _discovered_devices(self) -> list[selector.SelectOptionDict]:
        options: list[selector.SelectOptionDict] = []
        seen: set[str] = set()
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            uuids = {u.lower() for u in (info.service_uuids or ())}
            name = info.name or ""
            if (
                ADVERTISEMENT_UUID not in uuids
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

    async def async_step_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            address = _normalize_ble_address(user_input[CONF_ADDRESS])
            proxy_source = user_input.get(CONF_PROXY_SOURCE, "").upper().strip()
            if address is None:
                errors["base"] = "invalid_address"
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=DEFAULT_DEVICE_NAME,
                    data={
                        CONF_ADDRESS: address,
                        CONF_USER_ID: self._user_id,
                        CONF_PROXY_SOURCE: proxy_source,
                    },
                )

        devices = self._discovered_devices()
        if self._discovered_address and not any(
            opt["value"] == self._discovered_address for opt in devices
        ):
            devices.insert(
                0,
                selector.SelectOptionDict(
                    value=self._discovered_address, label=self._discovered_address
                ),
            )
        address_field: Any = (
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
        address_key = (
            vol.Required(CONF_ADDRESS, default=self._discovered_address)
            if self._discovered_address
            else vol.Required(CONF_ADDRESS)
        )
        return self.async_show_form(
            step_id="device",
            errors=errors,
            data_schema=vol.Schema(
                {
                    address_key: address_field,
                    vol.Optional(CONF_PROXY_SOURCE, default=""): _proxy_selector(self.hass),
                }
            ),
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> OptionsFlow:
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    """Handle runtime options for Anker SOLIX Local BLE."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init", menu_options=["battery_direction", "bluetooth_proxy", "wifi"]
        )

    async def async_step_bluetooth_proxy(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            proxy_source = user_input.get(CONF_PROXY_SOURCE, "").upper().strip()
            return self.async_create_entry(
                title="",
                data={**self.config_entry.options, CONF_PROXY_SOURCE: proxy_source},
            )
        current = self.config_entry.options.get(
            CONF_PROXY_SOURCE, self.config_entry.data.get(CONF_PROXY_SOURCE, "")
        )
        return self.async_show_form(
            step_id="bluetooth_proxy",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_PROXY_SOURCE, default=current): _proxy_selector(self.hass),
                }
            ),
        )

    async def async_step_battery_direction(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input}
            )
        return self.async_show_form(
            step_id="battery_direction",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_BATTERY_SIGN,
                        default=self.config_entry.options.get(CONF_BATTERY_SIGN, 0),
                    ): vol.In(
                        {
                            0: "Unverified",
                            1: "Device positive means charging",
                            -1: "Device positive means discharging",
                        }
                    ),
                }
            ),
        )

    async def async_step_wifi(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            ssid = user_input["ssid"]
            password = user_input["password"]
            ssid_bytes = ssid.encode("utf-8")
            password_bytes = password.encode("utf-8")
            coordinator = getattr(self.config_entry, "runtime_data", None)

            if not 1 <= len(ssid_bytes) <= 32 or b"\x00" in ssid_bytes:
                errors["ssid"] = "invalid_ssid"
            elif b"\x00" in password_bytes or len(password_bytes) > 64:
                errors["password"] = "invalid_password"
            elif coordinator is None or not coordinator.running:
                errors["base"] = "not_loaded"
            else:
                # Password lives only in this call, never in entity states/options,
                # service events, log messages or exception text.
                async def provision(client: Any) -> Any:
                    return await client.configure_wifi(ssid, password)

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
            data_schema=vol.Schema(
                {
                    vol.Required("ssid"): selector.TextSelector(),
                    vol.Required("password"): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
        )
