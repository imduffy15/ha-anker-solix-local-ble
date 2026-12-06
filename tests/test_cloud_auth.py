"""Offline tests for one-time Anker cloud user_id lookup."""

from __future__ import annotations

import aiohttp
import pytest

from custom_components.anker_solix_local.cloud_auth import (
    CannotConnectError,
    CaptchaRequiredError,
    InvalidAuthError,
    api_base_for_country,
    async_fetch_user_id,
)


class _FakeResp:
    def __init__(self, status: int, payload):
        self.status = status
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self, content_type=None):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    def __init__(self, resp):
        self._resp = resp
        self.calls = []

    def post(self, url, *, headers=None, json=None, timeout=None):
        self.calls.append((url, headers, json))
        return self._resp


def test_region_routing() -> None:
    assert api_base_for_country("ie") == "https://ankerpower-api-eu.anker.com"
    assert api_base_for_country("DE") == "https://ankerpower-api-eu.anker.com"
    assert api_base_for_country("US") == "https://ankerpower-api.anker.com"
    assert api_base_for_country("AU") == "https://ankerpower-api.anker.com"


async def test_successful_login_encrypts_password_and_returns_only_user_id() -> None:
    sess = _FakeSession(
        _FakeResp(200, {"code": 0, "data": {"user_id": " uid-12345 ", "auth_token": "secret-tok"}})
    )
    uid = await async_fetch_user_id(sess, " user@example.com ", "MySecretPass!", "ie")  # type: ignore[arg-type]
    assert uid == "uid-12345"
    url, headers, body = sess.calls[0]
    assert url == "https://ankerpower-api-eu.anker.com/passport/login"
    assert headers["country"] == "IE"
    assert body["email"] == "user@example.com"
    assert body["password"] != "MySecretPass!" and "MySecretPass" not in body["password"]
    pub = body["client_secret_info"]["public_key"]
    assert len(pub) == 130 and pub.startswith("04")


@pytest.mark.parametrize(
    ("resp", "expected_exc"),
    [
        (_FakeResp(200, {"code": 26006, "msg": "bad credentials"}), InvalidAuthError),
        (_FakeResp(200, {"code": 100032, "msg": "captcha"}), CaptchaRequiredError),
        (_FakeResp(200, {"code": 0, "data": {"captcha_id": "abc"}}), CaptchaRequiredError),
        (_FakeResp(503, {}), CannotConnectError),
        (_FakeResp(200, {"code": 0, "data": {}}), CannotConnectError),
        (_FakeResp(200, {"code": 99999}), CannotConnectError),
        (_FakeResp(200, ["unexpected-list"]), CannotConnectError),
        (_FakeResp(200, ValueError("not json")), CannotConnectError),
        (_FakeResp(200, aiohttp.ClientError("network down")), CannotConnectError),
    ],
)
async def test_error_mapping(resp, expected_exc) -> None:
    with pytest.raises(expected_exc):
        await async_fetch_user_id(_FakeSession(resp), "a@b.com", "pw", "GB")  # type: ignore[arg-type]


async def test_input_validation() -> None:
    sess = _FakeSession(_FakeResp(200, {}))
    with pytest.raises(InvalidAuthError):
        await async_fetch_user_id(sess, "a@b.com", "pw", "INVALID")  # type: ignore[arg-type]
    with pytest.raises(InvalidAuthError):
        await async_fetch_user_id(sess, "   ", "pw", "GB")  # type: ignore[arg-type]
    with pytest.raises(InvalidAuthError):
        await async_fetch_user_id(sess, "a@b.com", "", "GB")  # type: ignore[arg-type]
