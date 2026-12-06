"""Real Home Assistant config, discovery, reauth, reconfigure, and options flow tests."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.anker_solix_local.ble.protocol import SERVICE_UUID
from custom_components.anker_solix_local.cloud_auth import (
    CannotConnectError,
    CaptchaRequiredError,
    InvalidAuthError,
)
from custom_components.anker_solix_local.config_flow import _normalize_ble_address
from custom_components.anker_solix_local.const import (
    ADVERTISEMENT_UUID,
    CONF_ADDRESS,
    CONF_PROXY_SOURCE,
    CONF_USER_ID,
    DOMAIN,
)
from tests.conftest import TEST_ADDRESS, TEST_USER_ID, make_config_entry


def test_normalize_ble_address() -> None:
    assert _normalize_ble_address("30:76:f5:00:00:01") == "30:76:F5:00:00:01"
    assert _normalize_ble_address("30-76-f5-00-00-01") == "30:76:F5:00:00:01"
    assert _normalize_ble_address("3076f5000001") == "30:76:F5:00:00:01"
    assert (
        _normalize_ble_address("12345678-1234-5678-1234-56789abcdef0")
        == "12345678-1234-5678-1234-56789ABCDEF0"
    )
    assert _normalize_ble_address("not-an-address") is None
    assert _normalize_ble_address("") is None


@pytest.mark.usefixtures("mock_bluetooth_dependency")
async def test_user_flow_cloud_login_and_error_handling(hass: HomeAssistant) -> None:
    discovered = [
        SimpleNamespace(
            address="30-76-f5-00-00-01",
            name="AK-X1-0001",
            service_uuids=[ADVERTISEMENT_UUID],
        ),
        SimpleNamespace(
            address="30:76:F5:00:00:01",
            name="Duplicate",
            service_uuids=[SERVICE_UUID],
        ),
        SimpleNamespace(
            address="11:22:33:44:55:66",
            name="OtherDevice",
            service_uuids=["00001800-0000-1000-8000-00805f9b34fb"],
        ),
    ]
    scanners = [
        SimpleNamespace(source="0c:8b:95:00:00:02", name="GL-S10", connectable=True),
        SimpleNamespace(source="0c:8b:95:00:00:02", name="GL-S10 dup", connectable=True),
        SimpleNamespace(source="passive", name="Passive", connectable=False),
    ]

    with (
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_discovered_service_info",
            return_value=discovered,
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_current_scanners",
            return_value=scanners,
        ),
        patch(
            "custom_components.anker_solix_local.async_setup_entry",
            return_value=True,
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.MENU
        assert result["step_id"] == "user"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud_login"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "cloud_login"

        # Cloud auth errors surface cleanly without leaking secrets
        for exc, expected_err in (
            (InvalidAuthError("bad"), "invalid_auth"),
            (CaptchaRequiredError("cap"), "captcha_required"),
            (CannotConnectError("net"), "cannot_connect"),
        ):
            with patch(
                "custom_components.anker_solix_local.config_flow.async_fetch_user_id",
                side_effect=exc,
            ):
                err_res = await hass.config_entries.flow.async_configure(
                    result["flow_id"],
                    {"email": "a@example.com", "password": "pw", "country": "IE"},
                )
            assert err_res["type"] is FlowResultType.FORM
            assert err_res["errors"] == {"base": expected_err}

        with patch(
            "custom_components.anker_solix_local.config_flow.async_fetch_user_id",
            return_value=TEST_USER_ID,
        ):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {"email": "a@example.com", "password": "pw", "country": "IE"},
            )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "device"

        # Invalid address rejected cleanly
        bad_addr = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADDRESS: "bad-mac", CONF_PROXY_SOURCE: ""},
        )
        assert bad_addr["type"] is FlowResultType.FORM
        assert bad_addr["errors"] == {"base": "invalid_address"}

        # Valid submission creates entry with proxy_source stored in options
        created = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADDRESS: "30-76-f5-00-00-01", CONF_PROXY_SOURCE: "0c:8b:95:00:00:02"},
        )
        assert created["type"] is FlowResultType.CREATE_ENTRY
        assert created["data"] == {
            CONF_ADDRESS: TEST_ADDRESS,
            CONF_USER_ID: TEST_USER_ID,
        }
        assert created["options"] == {CONF_PROXY_SOURCE: "0C:8B:95:00:00:02"}
        assert "password" not in created["data"]
        assert "email" not in created["data"]


@pytest.mark.usefixtures("mock_bluetooth_dependency")
async def test_manual_and_bluetooth_discovery_flows(hass: HomeAssistant) -> None:
    with (
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_discovered_service_info",
            return_value=[],
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_current_scanners",
            return_value=[],
        ),
        patch(
            "custom_components.anker_solix_local.async_setup_entry",
            return_value=True,
        ),
    ):
        # Invalid Bluetooth discovery address aborts
        bad_info = SimpleNamespace(address="invalid", name="AK-BAD")
        aborted = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_BLUETOOTH},
            data=bad_info,  # type: ignore[arg-type]
        )
        assert aborted["type"] is FlowResultType.ABORT
        assert aborted["reason"] == "invalid_address"

        # Valid Bluetooth discovery leads to user menu -> manual -> prefilled device
        good_info = SimpleNamespace(address="30:76:f5:00:00:01", name="AK-X1")
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_BLUETOOTH},
            data=good_info,  # type: ignore[arg-type]
        )
        assert result["type"] is FlowResultType.MENU
        assert result["step_id"] == "user"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "manual"}
        )
        assert result["step_id"] == "manual"

        # Blank or overlong user_id rejected
        bad_uid = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_USER_ID: "   "}
        )
        assert bad_uid["errors"] == {"base": "invalid_user_id"}

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_USER_ID: f"  {TEST_USER_ID}  "}
        )
        assert result["step_id"] == "device"

        created = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: TEST_ADDRESS, CONF_PROXY_SOURCE: ""}
        )
        assert created["type"] is FlowResultType.CREATE_ENTRY
        assert created["data"][CONF_USER_ID] == TEST_USER_ID

        # Second discovery for same address aborts as already_configured
        dup = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_BLUETOOTH},
            data=good_info,  # type: ignore[arg-type]
        )
        assert dup["type"] is FlowResultType.ABORT
        assert dup["reason"] == "already_configured"


@pytest.mark.usefixtures("mock_bluetooth_dependency")
async def test_reauth_and_reconfigure_flows_reload_once(hass: HomeAssistant) -> None:
    entry = make_config_entry(user_id="old-uid", proxy_source="OLD-PROXY")
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_discovered_service_info",
            return_value=[],
        ),
        patch(
            "custom_components.anker_solix_local.config_flow.bluetooth.async_current_scanners",
            return_value=[],
        ),
        patch.object(
            hass.config_entries,
            "async_schedule_reload",
            wraps=hass.config_entries.async_schedule_reload,
        ) as mock_reload,
    ):
        # Reauth via manual entry
        reauth = await entry.start_reauth_flow(hass)
        assert reauth["type"] is FlowResultType.MENU
        assert reauth["step_id"] == "reauth_confirm"
        reauth = await hass.config_entries.flow.async_configure(
            reauth["flow_id"], {"next_step_id": "manual"}
        )
        done = await hass.config_entries.flow.async_configure(
            reauth["flow_id"], {CONF_USER_ID: "new-uid"}
        )
        assert done["type"] is FlowResultType.ABORT
        assert done["reason"] == "reauth_successful"
        assert entry.data[CONF_USER_ID] == "new-uid"
        assert mock_reload.call_count == 1

        mock_reload.reset_mock()

        # Reconfigure device (address + proxy)
        reconf = await entry.start_reconfigure_flow(hass)
        assert reconf["type"] is FlowResultType.MENU
        assert reconf["step_id"] == "reconfigure"
        reconf = await hass.config_entries.flow.async_configure(
            reconf["flow_id"], {"next_step_id": "reconfigure_device"}
        )
        bad = await hass.config_entries.flow.async_configure(
            reconf["flow_id"], {CONF_ADDRESS: "nope", CONF_PROXY_SOURCE: ""}
        )
        assert bad["errors"] == {"base": "invalid_address"}

        updated = await hass.config_entries.flow.async_configure(
            reconf["flow_id"],
            {CONF_ADDRESS: "30:76:F5:00:00:99", CONF_PROXY_SOURCE: "new-proxy"},
        )
        assert updated["type"] is FlowResultType.ABORT
        assert updated["reason"] == "reconfigure_successful"
        assert entry.unique_id == "30:76:F5:00:00:99"
        assert entry.data[CONF_ADDRESS] == "30:76:F5:00:00:99"
        assert entry.options[CONF_PROXY_SOURCE] == "NEW-PROXY"
        assert mock_reload.call_count == 1

        # Reconfigure credentials via cloud login
        reconf2 = await entry.start_reconfigure_flow(hass)
        reconf2 = await hass.config_entries.flow.async_configure(
            reconf2["flow_id"], {"next_step_id": "cloud_login"}
        )
        with patch(
            "custom_components.anker_solix_local.config_flow.async_fetch_user_id",
            return_value="cloud-refreshed-uid",
        ):
            done2 = await hass.config_entries.flow.async_configure(
                reconf2["flow_id"],
                {"email": "a@example.com", "password": "pw", "country": "IE"},
            )
        assert done2["type"] is FlowResultType.ABORT
        assert done2["reason"] == "reconfigure_successful"
        assert entry.data[CONF_USER_ID] == "cloud-refreshed-uid"


@pytest.mark.usefixtures("mock_bluetooth_dependency")
async def test_options_flow_proxy_pinning_and_wifi_provisioning(hass: HomeAssistant) -> None:
    entry = make_config_entry(proxy_source="")
    entry.add_to_hass(hass)

    with patch(
        "custom_components.anker_solix_local.config_flow.bluetooth.async_current_scanners",
        return_value=[],
    ):
        # 1. Proxy pinning update
        opt = await hass.config_entries.options.async_init(entry.entry_id)
        assert opt["type"] is FlowResultType.MENU
        assert opt["step_id"] == "init"
        opt = await hass.config_entries.options.async_configure(
            opt["flow_id"], {"next_step_id": "bluetooth_proxy"}
        )
        done = await hass.config_entries.options.async_configure(
            opt["flow_id"], {CONF_PROXY_SOURCE: "0c:8b:95:00:00:02"}
        )
        assert done["type"] is FlowResultType.CREATE_ENTRY
        assert entry.options[CONF_PROXY_SOURCE] == "0C:8B:95:00:00:02"

        # 2. Wi-Fi provisioning validation, unloaded error, failure, and open/WPA success
        opt = await hass.config_entries.options.async_init(entry.entry_id)
        opt = await hass.config_entries.options.async_configure(
            opt["flow_id"], {"next_step_id": "wifi"}
        )
        res = await hass.config_entries.options.async_configure(
            opt["flow_id"], {"ssid": "bad\x00ssid", "password": "ok"}
        )
        assert res["errors"] == {"ssid": "invalid_ssid"}

        res = await hass.config_entries.options.async_configure(
            opt["flow_id"], {"ssid": "MyWiFi", "password": "p" * 65}
        )
        assert res["errors"] == {"password": "invalid_password"}

        # Not loaded yet
        res = await hass.config_entries.options.async_configure(
            opt["flow_id"], {"ssid": "MyWiFi", "password": "secret"}
        )
        assert res["errors"] == {"base": "not_loaded"}

        # Loaded coordinator failing provisioning
        fake_coord = SimpleNamespace(
            running=True,
            async_configure_wifi=AsyncMock(side_effect=HomeAssistantError("timeout")),
        )
        entry.runtime_data = fake_coord
        res = await hass.config_entries.options.async_configure(
            opt["flow_id"], {"ssid": "MyWiFi", "password": "secret"}
        )
        assert res["errors"] == {"base": "wifi_outcome_unknown"}

        # Successful open Wi-Fi submission (empty password) never stores credentials
        fake_coord.async_configure_wifi = AsyncMock(return_value=None)
        res = await hass.config_entries.options.async_configure(
            opt["flow_id"], {"ssid": "OpenGuest", "password": ""}
        )
        assert res["type"] is FlowResultType.ABORT
        assert res["reason"] == "wifi_submitted"
        fake_coord.async_configure_wifi.assert_awaited_once_with("OpenGuest", "")
        assert "password" not in entry.options and "ssid" not in entry.options
