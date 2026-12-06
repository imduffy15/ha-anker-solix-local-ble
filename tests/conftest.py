"""Shared helpers and fixtures for Anker SOLIX Local BLE tests."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from custom_components.anker_solix_local.ble.protocol import (
    AAD,
    BOOTSTRAP_IV,
    BOOTSTRAP_KEY,
    Frame,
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


def make_fake_entry(
    *,
    entry_id: str = "entry-1",
    unique_id: str = "30:76:F5:00:00:01",
    address: str = "30:76:F5:00:00:01",
    user_id: str = "uid-owner-123",
    proxy_source: str = "",
    options: dict[str, Any] | None = None,
    title: str = "Anker X1 BLE",
    version: int = 1,
) -> SimpleNamespace:
    """Create a lightweight ConfigEntry stub compatible with coordinator/entities."""
    return SimpleNamespace(
        entry_id=entry_id,
        domain="anker_solix_local",
        title=title,
        version=version,
        unique_id=unique_id,
        data={
            "address": address,
            "user_id": user_id,
            "proxy_source": proxy_source,
        },
        options=dict(options or {}),
        runtime_data=None,
        async_on_unload=lambda _cb: None,
    )
