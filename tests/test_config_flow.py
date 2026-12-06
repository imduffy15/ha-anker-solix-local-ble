"""Tests for config, Bluetooth discovery, reauth, reconfigure, and options flows."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.anker_solix_local.cloud_auth import (
    CannotConnectError,
    CaptchaRequiredError,
    InvalidAuthError,
)
from custom_components.anker_solix_local.config_flow import (
    ConfigFlow,
    OptionsFlow,
    _normalize_ble_address,
)
from tests.conftest import make_fake_entry


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("30:76:f5:00:00:01", "30:76:F5:00:00:01"),
        ("30-76-F5-00-00-01", "30:76:F5:00:00:01"),
        ("3076f5000001", "30:76:F5:00:00:01"),
        ("12345678-1234-1234-1234-1234567890ab", "12345678-1234-1234-1234-1234567890AB"),
        ("", None),
        ("not-a-mac", None),
        ("ZZ:76:F5:00:00:01", None),
    ],
)
def test_normalize_ble_address(raw: str, expected: str | None) -> None:
    assert _normalize_ble_address(raw) == expected


async def test_config_flow_cloud_login_and_device_selection() -> None:
    flow = ConfigFlow()
    flow.hass = SimpleNamespace(config=SimpleNamespace(country="IE"))  # type: ignore[assignment]
    flow.async_set_unique_id = AsyncMock()  # type: ignore[method-assign]
    flow._abort_if_unique_id_configured = lambda **_kw: None  # type: ignore[method-assign]

    menu = await flow.async_step_user()
    assert menu["type"] == "menu" and menu["menu_options"] == ["cloud_login", "manual"]

    fake_adv = SimpleNamespace(
        address="30:76:f5:00:00:01",
        name="AK7PER0G00000001",
        service_uuids=["0000ff09-0000-1000-8000-00805f9b34fb"],
    )
    fake_scanner = SimpleNamespace(
        source="0c:8b:95:00:00:02", name="GL-S10 Proxy", connectable=True
    )

    with (
        patch(
            "custom_components.anker_solix_local.config_flow.aiohttp_client.async_get_clientsession",
            return_value=object(),
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.async_fetch_user_id",
            AsyncMock(return_value="uid-999"),
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_discovered_service_info",
            return_value=[fake_adv],
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_current_scanners",
            return_value=[fake_scanner],
        ),
    ):
        step = await flow.async_step_cloud_login(
            {"email": "u@e.com", "password": "pw", "country": "IE"}
        )
        assert step["type"] == "form" and step["step_id"] == "device"
        bad = await flow.async_step_device({"address": "invalid!", "proxy_source": ""})
        assert bad["type"] == "form" and bad["errors"] == {"base": "invalid_address"}

        entry = await flow.async_step_device(
            {"address": "30-76-f5-00-00-01", "proxy_source": "0c:8b:95:00:00:02"}
        )
        assert entry["type"] == "create_entry"
        assert entry["data"] == {
            "address": "30:76:F5:00:00:01",
            "user_id": "uid-999",
            "proxy_source": "0C:8B:95:00:00:02",
        }
        assert "email" not in entry["data"] and "password" not in entry["data"]


@pytest.mark.parametrize(
    ("exc", "err_key"),
    [
        (InvalidAuthError("bad"), "invalid_auth"),
        (CaptchaRequiredError("cap"), "captcha_required"),
        (CannotConnectError("net"), "cannot_connect"),
    ],
)
async def test_config_flow_cloud_login_error_mapping(exc, err_key: str) -> None:
    flow = ConfigFlow()
    flow.hass = SimpleNamespace(config=SimpleNamespace(country="GB"))  # type: ignore[assignment]
    with (
        patch(
            "custom_components.anker_solix_local.config_flow.aiohttp_client.async_get_clientsession",
            return_value=object(),
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.async_fetch_user_id",
            AsyncMock(side_effect=exc),
        ),
    ):
        res = await flow.async_step_cloud_login(
            {"email": "u@e.com", "password": "pw", "country": "GB"}
        )
        assert res["type"] == "form" and res["errors"] == {"base": err_key}


async def test_config_flow_manual_and_bluetooth_discovery() -> None:
    flow = ConfigFlow()
    flow.hass = SimpleNamespace(config=SimpleNamespace(country="DE"))  # type: ignore[assignment]
    flow.context = {}  # type: ignore[assignment]
    flow.async_set_unique_id = AsyncMock()  # type: ignore[method-assign]
    flow._abort_if_unique_id_configured = lambda **_kw: None  # type: ignore[method-assign]

    discovery = SimpleNamespace(address="30:76:f5:00:00:09", name="AK7PER0G00000009")
    res = await flow.async_step_bluetooth(discovery)  # type: ignore[arg-type]
    assert res["type"] == "menu" and res["step_id"] == "user"
    assert flow.context["title_placeholders"] == {"name": "AK7PER0G00000009"}

    bad_manual = await flow.async_step_manual({"user_id": "   "})
    assert bad_manual["type"] == "form" and bad_manual["errors"] == {"base": "invalid_user_id"}

    with (
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_discovered_service_info",
            return_value=[],
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_current_scanners",
            return_value=[],
        ),
    ):
        step = await flow.async_step_manual({"user_id": " manual-uid "})
        assert step["type"] == "form" and step["step_id"] == "device"
        entry = await flow.async_step_device({"address": "30:76:f5:00:00:09", "proxy_source": ""})
        assert entry["type"] == "create_entry"
        assert entry["data"] == {
            "address": "30:76:F5:00:00:09",
            "user_id": "manual-uid",
            "proxy_source": "",
        }


async def test_reauth_and_reconfigure_flows() -> None:
    existing = make_fake_entry()

    # Reauth via manual entry
    reauth = ConfigFlow()
    reauth.hass = SimpleNamespace(config=SimpleNamespace(country="IE"))  # type: ignore[assignment]
    reauth._get_reauth_entry = lambda: existing  # type: ignore[method-assign]
    reauth.async_update_reload_and_abort = MagicMock(
        return_value={"type": "abort", "reason": "reauth_successful"}
    )
    menu = await reauth.async_step_reauth(existing.data)
    assert menu["type"] == "menu" and menu["step_id"] == "reauth_confirm"
    result = await reauth.async_step_manual({"user_id": "new-uid-777"})
    assert result == {"type": "abort", "reason": "reauth_successful"}
    reauth.async_update_reload_and_abort.assert_called_once_with(
        existing, data_updates={"user_id": "new-uid-777"}
    )

    # Reconfigure device address and proxy
    reconf = ConfigFlow()
    reconf.hass = SimpleNamespace(config=SimpleNamespace(country="IE"))  # type: ignore[assignment]
    reconf._get_reconfigure_entry = lambda: existing  # type: ignore[method-assign]
    reconf.async_set_unique_id = AsyncMock()  # type: ignore[method-assign]
    reconf._abort_if_unique_id_configured = lambda **_kw: None  # type: ignore[method-assign]
    reconf.async_update_reload_and_abort = MagicMock(
        return_value={"type": "abort", "reason": "reconfigure_successful"}
    )
    rmenu = await reconf.async_step_reconfigure()
    assert rmenu["type"] == "menu" and rmenu["step_id"] == "reconfigure"
    with (
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_discovered_service_info",
            return_value=[],
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_current_scanners",
            return_value=[],
        ),
    ):
        form = await reconf.async_step_reconfigure_device()
        assert form["type"] == "form" and form["step_id"] == "reconfigure_device"
        res = await reconf.async_step_reconfigure_device(
            {"address": "30:76:f5:00:00:22", "proxy_source": "0c:8b:95:00:00:02"}
        )
        assert res == {"type": "abort", "reason": "reconfigure_successful"}
        reconf.async_update_reload_and_abort.assert_called_once_with(
            existing,
            unique_id="30:76:F5:00:00:22",
            data_updates={
                "address": "30:76:F5:00:00:22",
                "proxy_source": "0C:8B:95:00:00:02",
            },
            options={"proxy_source": "0C:8B:95:00:00:02"},
        )


async def test_options_flow_proxy_battery_direction_and_wifi() -> None:
    fake_scanner = SimpleNamespace(
        source="0c:8b:95:00:00:02", name="GL-S10 Proxy", connectable=True
    )
    coordinator = SimpleNamespace(
        running=True,
        next_wifi_read=999,
        async_control=AsyncMock(return_value=None),
    )
    fake_entry = make_fake_entry(options={"battery_sign": -1})
    fake_entry.runtime_data = coordinator

    opt = OptionsFlow()
    opt.handler = "entry-1"
    opt.hass = SimpleNamespace(  # type: ignore[assignment]
        config_entries=SimpleNamespace(async_get_known_entry=lambda _id: fake_entry)
    )

    with patch(
        "custom_components.anker_solix_local.config_flow.bluetooth.async_current_scanners",
        return_value=[fake_scanner],
    ):
        menu = await opt.async_step_init()
        assert menu["menu_options"] == ["battery_direction", "bluetooth_proxy", "wifi"]

        form = await opt.async_step_bluetooth_proxy()
        assert form["type"] == "form" and form["step_id"] == "bluetooth_proxy"
        saved = await opt.async_step_bluetooth_proxy({"proxy_source": "0c:8b:95:00:00:02"})
        assert saved["type"] == "create_entry"
        assert saved["data"] == {"battery_sign": -1, "proxy_source": "0C:8B:95:00:00:02"}

    # Battery direction
    saved_dir = await opt.async_step_battery_direction({"battery_sign": 1})
    assert saved_dir["type"] == "create_entry" and saved_dir["data"]["battery_sign"] == 1

    # Wi-Fi validation catches invalid SSID/password before touching BLE
    bad_ssid = await opt.async_step_wifi({"ssid": "", "password": "secret"})
    assert bad_ssid["type"] == "form" and bad_ssid["errors"] == {"ssid": "invalid_ssid"}
    bad_pw = await opt.async_step_wifi({"ssid": "Home", "password": "x" * 65})
    assert bad_pw["type"] == "form" and bad_pw["errors"] == {"password": "invalid_password"}
    coordinator.async_control.assert_not_called()

    # Unloaded entry returns not_loaded without crashing
    fake_entry.runtime_data = None
    unloaded = await opt.async_step_wifi({"ssid": "Home", "password": "secret"})
    assert unloaded["type"] == "form" and unloaded["errors"] == {"base": "not_loaded"}

    # Failure maps to wifi_outcome_unknown
    fake_entry.runtime_data = coordinator
    coordinator.async_control.side_effect = HomeAssistantError("ble error")
    failed = await opt.async_step_wifi({"ssid": "Home", "password": "secret"})
    assert failed["type"] == "form" and failed["errors"] == {"base": "wifi_outcome_unknown"}

    # Success aborts cleanly and resets next_wifi_read
    coordinator.async_control.side_effect = None
    ok = await opt.async_step_wifi({"ssid": "Home", "password": "secret"})
    assert ok["type"] == "abort" and ok["reason"] == "wifi_submitted"
    assert coordinator.next_wifi_read == 0
