"""Shared helpers and fixtures for Anker SOLIX Local BLE tests."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.anker_solix_local.ble.protocol import (
    AAD,
    BOOTSTRAP_IV,
    BOOTSTRAP_KEY,
    Frame,
)
from custom_components.anker_solix_local.const import (
    CONF_ADDRESS,
    CONF_PROXY_SOURCE,
    CONF_USER_ID,
    DEFAULT_DEVICE_NAME,
    DOMAIN,
)

TEST_ADDRESS = "30:76:F5:00:00:01"
TEST_USER_ID = "uid-owner-123"


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(request: pytest.FixtureRequest) -> Generator[None]:
    """Enable custom integrations whenever a test uses the real Home Assistant ``hass`` fixture."""
    if "hass" in request.fixturenames:
        request.getfixturevalue("enable_custom_integrations")
    yield


@pytest.fixture
def mock_bluetooth_dependency() -> Generator[None]:
    """Stub Home Assistant's bluetooth_adapters setup so integration entries load cleanly offline."""
    with (
        patch("homeassistant.components.bluetooth_adapters.async_setup", return_value=True),
        patch("homeassistant.components.bluetooth.async_setup", return_value=True),
        patch("homeassistant.components.bluetooth.async_setup_entry", return_value=True),
    ):
        yield


def make_config_entry(
    *,
    entry_id: str = "entry-1",
    unique_id: str = TEST_ADDRESS,
    address: str = TEST_ADDRESS,
    user_id: str = TEST_USER_ID,
    proxy_source: str = "",
    options: dict[str, Any] | None = None,
    title: str = DEFAULT_DEVICE_NAME,
) -> MockConfigEntry:
    """Create a real Home Assistant MockConfigEntry for Anker SOLIX Local BLE."""
    merged_options = {CONF_PROXY_SOURCE: proxy_source, **(options or {})}
    return MockConfigEntry(
        domain=DOMAIN,
        entry_id=entry_id,
        unique_id=unique_id,
        title=title,
        version=1,
        data={
            CONF_ADDRESS: address,
            CONF_USER_ID: user_id,
        },
        options=merged_options,
    )


def encrypt_frame(
    function: int,
    opcode: int,
    payload: bytes,
    *,
    key: bytes = BOOTSTRAP_KEY,
    iv: bytes = BOOTSTRAP_IV,
    encrypted: bool = True,
    header_control: int = 0,
) -> bytes:
    """Build a wire-encoded (and optionally AES-GCM encrypted) FF09 frame."""
    body = AESGCM(key).encrypt(iv, payload, AAD) if encrypted else payload
    return Frame(
        function=function,
        opcode=opcode,
        payload=body,
        encrypted=encrypted,
        header_control=header_control,
    ).encode()
