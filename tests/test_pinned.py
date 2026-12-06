"""Tests for strict Bluetooth proxy pinning via habluetooth and bleak_retry_connector."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from habluetooth import usage, wrappers
import pytest

usage.install_multiple_bleak_catcher()

from bleak import BleakError  # noqa: E402
from bleak.backends.device import BLEDevice  # noqa: E402
import bleak_retry_connector  # noqa: E402
from bleak_retry_connector import establish_connection  # noqa: E402

from custom_components.anker_solix_local import pinned  # noqa: E402

ADDR, GL, AP = "30:76:F5:00:00:01", "0C:8B:95:00:00:02", "AA:BB:CC:DD:EE:FF"


def _make_path(source: str, rssi: int, used: list[str], *, can: bool = True):
    class Backend:
        def __init__(self, device, **kw):
            self.is_connected = False

        async def connect(self, *a, **kw):
            used.append(source)
            self.is_connected = True

        async def disconnect(self):
            self.is_connected = False

        def set_disconnected_callback(self, cb):
            pass

    dev = BLEDevice(ADDR, "X1", {"source": source})
    scanner = SimpleNamespace(
        source=source,
        name=source,
        adapter_idx=None,
        _clients=set(),
        connector=SimpleNamespace(client=Backend, can_connect=lambda: can),
        connection_failures=lambda a: 0,
        _connection_failures=lambda a: 0,
        connections_in_progress=lambda: 0,
        _connections_in_progress=lambda: 0,
        get_allocations=lambda: None,
        _add_connecting=lambda a: None,
        _finished_connecting=lambda a, ok: None,
    )
    return SimpleNamespace(
        scanner=scanner,
        ble_device=dev,
        advertisement=SimpleNamespace(rssi=rssi),
        score_connection_path=lambda d: rssi,
    )


async def _attempt(paths, cls, used: list[str]):
    used.clear()
    manager = SimpleNamespace(
        shutdown=False,
        get_bluez_mgmt_ctl=lambda: None,
        async_scanner_devices_by_address=lambda a, c: paths,
        async_scanner_by_source=lambda s: next(p.scanner for p in paths if p.scanner.source == s),
        async_current_scanners=list,
        async_address_reachability_diagnostics=lambda *a: "",
    )

    async def none(*a):
        return []

    with (
        patch.object(wrappers, "get_manager", lambda: manager),
        patch("bleak_retry_connector.get_connected_devices", none),
    ):
        dev = paths[-1].ble_device
        return await establish_connection(cls, dev, "X1", max_attempts=1)


async def test_proxy_pinning_enforced_case_insensitive_and_no_fallback() -> None:
    used: list[str] = []
    unpinned = bleak_retry_connector.BleakClientWithServiceCache
    pinned_cls = pinned.pinned_client_class(GL)
    ap = _make_path(AP, -84, used)
    gl = _make_path(GL.lower(), -92, used)  # lowercase scanner source

    # Unpinned routes to stronger AP even when GL's BLEDevice was passed
    await _attempt([ap, gl], unpinned, used)
    assert used == [AP]

    # Pinned routes strictly to GL (case-insensitive) and marks pin_enforced
    client = await _attempt([ap, gl], pinned_cls, used)
    assert used == [GL.lower()] and client.pin_enforced

    # Never falls back when pinned proxy is missing or out of slots
    for paths in ([ap], [ap, _make_path(GL, -80, used, can=False)]):
        with pytest.raises(BleakError):
            await _attempt(paths, pinned_cls, used)
        assert used == []
