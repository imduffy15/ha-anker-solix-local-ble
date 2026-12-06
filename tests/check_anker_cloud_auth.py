"""Offline tests for one-time Anker cloud user_id lookup and config flow."""
import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else "custom_components")

from anker_solix_local.cloud_auth import (
    CannotConnectError,
    CaptchaRequiredError,
    InvalidAuthError,
    api_base_for_country,
    async_fetch_user_id,
)
from anker_solix_local.config_flow import ConfigFlow, OptionsFlow


class _FakeResp:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self, content_type=None):
        return self._payload


class _FakeSession:
    def __init__(self, resp):
        self._resp = resp
        self.calls = []

    def post(self, url, *, headers=None, json=None, timeout=None):
        self.calls.append((url, headers, json))
        return self._resp


async def main():
    # 1. Region selection
    assert api_base_for_country("ie") == "https://ankerpower-api-eu.anker.com"
    assert api_base_for_country("DE") == "https://ankerpower-api-eu.anker.com"
    assert api_base_for_country("US") == "https://ankerpower-api.anker.com"
    assert api_base_for_country("AU") == "https://ankerpower-api.anker.com"

    # 2. Successful one-time login returns user_id and encrypts password
    sess = _FakeSession(_FakeResp(200, {"code": 0, "data": {"user_id": "uid-12345", "auth_token": "secret-tok"}}))
    uid = await async_fetch_user_id(sess, "user@example.com", "MySecretPass!", "ie")
    assert uid == "uid-12345"
    url, headers, body = sess.calls[0]
    assert url == "https://ankerpower-api-eu.anker.com/passport/login"
    assert headers["country"] == "IE"
    assert body["email"] == "user@example.com"
    assert body["password"] != "MySecretPass!" and "MySecretPass" not in body["password"]
    pub = body["client_secret_info"]["public_key"]
    assert len(pub) == 130 and pub.startswith("04")

    # 3. Error mapping
    for resp, expected_exc in (
        (_FakeResp(200, {"code": 26006, "msg": "bad credentials"}), InvalidAuthError),
        (_FakeResp(200, {"code": 100032, "msg": "captcha"}), CaptchaRequiredError),
        (_FakeResp(200, {"code": 0, "data": {"captcha_id": "abc"}}), CaptchaRequiredError),
        (_FakeResp(503, {}), CannotConnectError),
        (_FakeResp(200, {"code": 0, "data": {}}), CannotConnectError),
    ):
        try:
            await async_fetch_user_id(_FakeSession(resp), "a@b.com", "pw", "GB")
        except expected_exc:
            pass
        else:
            raise AssertionError(f"Expected {expected_exc.__name__}")

    try:
        await async_fetch_user_id(sess, "a@b.com", "pw", "INVALID")
    except InvalidAuthError:
        pass
    else:
        raise AssertionError("Invalid country should raise InvalidAuthError")

    # 4. ConfigFlow: cloud_login -> device -> create_entry (no email/password stored)
    flow = ConfigFlow()
    flow.hass = SimpleNamespace(config=SimpleNamespace(country="IE"))
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = lambda: None

    menu = await flow.async_step_user()
    assert menu["type"] == "menu" and menu["menu_options"] == ["cloud_login", "manual"]

    fake_adv = SimpleNamespace(
        address="30:76:f5:00:00:01",
        name="AK7PER0G00000001",
        service_uuids=["0000ff09-0000-1000-8000-00805f9b34fb"],
    )
    fake_scanner = SimpleNamespace(source="0c:8b:95:00:00:02", name="GL-S10 Proxy", connectable=True)

    with (
        patch("anker_solix_local.config_flow.aiohttp_client.async_get_clientsession", return_value=sess),
        patch("anker_solix_local.config_flow.async_fetch_user_id", AsyncMock(return_value="uid-999")),
        patch("anker_solix_local.config_flow.bluetooth.async_discovered_service_info", return_value=[fake_adv]),
        patch("anker_solix_local.config_flow.bluetooth.async_current_scanners", return_value=[fake_scanner]),
    ):
        step = await flow.async_step_cloud_login({"email": "u@e.com", "password": "pw", "country": "IE"})
        assert step["type"] == "form" and step["step_id"] == "device"
        entry = await flow.async_step_device({"address": "30:76:f5:00:00:01", "proxy_source": "0c:8b:95:00:00:02"})
        assert entry["type"] == "create_entry"
        assert entry["data"] == {
            "address": "30:76:F5:00:00:01",
            "user_id": "uid-999",
            "proxy_source": "0C:8B:95:00:00:02",
        }
        assert "email" not in entry["data"] and "password" not in entry["data"]

    # 5. ConfigFlow: cloud_login errors map cleanly
    for exc, err_key in (
        (InvalidAuthError("bad"), "invalid_auth"),
        (CaptchaRequiredError("cap"), "captcha_required"),
        (CannotConnectError("net"), "cannot_connect"),
    ):
        flow2 = ConfigFlow()
        flow2.hass = SimpleNamespace(config=SimpleNamespace(country="GB"))
        with (
            patch("anker_solix_local.config_flow.aiohttp_client.async_get_clientsession", return_value=sess),
            patch("anker_solix_local.config_flow.async_fetch_user_id", AsyncMock(side_effect=exc)),
        ):
            res = await flow2.async_step_cloud_login({"email": "u@e.com", "password": "pw", "country": "GB"})
            assert res["type"] == "form" and res["errors"]["base"] == err_key

    # 6. ConfigFlow: manual fallback works
    flow3 = ConfigFlow()
    flow3.hass = SimpleNamespace(config=SimpleNamespace(country="DE"))
    flow3.async_set_unique_id = AsyncMock()
    flow3._abort_if_unique_id_configured = lambda: None
    with (
        patch("anker_solix_local.config_flow.bluetooth.async_discovered_service_info", return_value=[]),
        patch("anker_solix_local.config_flow.bluetooth.async_current_scanners", return_value=[]),
    ):
        step = await flow3.async_step_manual({"user_id": " manual-uid "})
        assert step["type"] == "form" and step["step_id"] == "device"
        entry = await flow3.async_step_device({"address": "30:76:f5:00:00:02", "proxy_source": ""})
        assert entry["type"] == "create_entry"
        assert entry["data"] == {"address": "30:76:F5:00:00:02", "user_id": "manual-uid", "proxy_source": ""}

    # 7. OptionsFlow: bluetooth_proxy allows changing or unpinning proxy_source
    opt = OptionsFlow()
    fake_entry = SimpleNamespace(
        data={"address": "30:76:F5:00:00:01", "user_id": "uid-999", "proxy_source": ""},
        options={"battery_sign": -1},
    )
    opt.handler = "entry-1"
    opt.hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_get_known_entry=lambda _id: fake_entry)
    )
    with patch("anker_solix_local.config_flow.bluetooth.async_current_scanners", return_value=[fake_scanner]):
        menu = await opt.async_step_init()
        assert "bluetooth_proxy" in menu["menu_options"]
        form = await opt.async_step_bluetooth_proxy()
        assert form["type"] == "form" and form["step_id"] == "bluetooth_proxy"
        saved = await opt.async_step_bluetooth_proxy({"proxy_source": "0c:8b:95:00:00:02"})
        assert saved["type"] == "create_entry"
        assert saved["data"] == {"battery_sign": -1, "proxy_source": "0C:8B:95:00:00:02"}

    # 8. SolixClient exposes every method called by coordinator/services/options
    from anker_solix_local.ble import SolixClient
    for method in (
        "connect", "disconnect", "read_property", "read_properties",
        "read_voltages", "set_verified_settings", "scan_wifi",
        "get_wifi_status", "configure_wifi",
    ):
        assert callable(getattr(SolixClient, method, None)), f"Missing SolixClient.{method}"

    print("PASS: cloud login encryption, region routing, error handling, and config/options flow paths")


asyncio.run(main())
