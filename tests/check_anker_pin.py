"""Run inside the HA container. Fake scanners only; never connects to a device.

argv[1] is the directory that holds custom_components (default /config).
"""
import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else '/config')
from habluetooth import usage, wrappers
usage.install_multiple_bleak_catcher()  # what HA does at startup
from bleak import BleakError
from bleak.backends.device import BLEDevice
from bleak_retry_connector import establish_connection
from custom_components.anker_solix_local import pinned, coordinator
print('testing', pinned.__file__)

ADDR, GL, AP = '30:76:F5:00:00:01', '0C:8B:95:00:00:02', 'AA:BB:CC:DD:EE:FF'
used = []

def path(source, rssi, can=True):
    class Backend:
        def __init__(self, device, **kw): self.is_connected = False
        async def connect(self, *a, **kw):
            used.append(source); self.is_connected = True
        async def disconnect(self): self.is_connected = False
        def set_disconnected_callback(self, cb): pass
    dev = BLEDevice(ADDR, 'X1', {'source': source})
    scanner = SimpleNamespace(
        source=source, name=source, adapter_idx=None, _clients=set(),
        connector=SimpleNamespace(client=Backend, can_connect=lambda: can),
        connection_failures=lambda a: 0, connections_in_progress=lambda: 0,
        get_allocations=lambda: None, _add_connecting=lambda a: None,
        _finished_connecting=lambda a, ok: None)
    return SimpleNamespace(scanner=scanner, ble_device=dev,
                           advertisement=SimpleNamespace(rssi=rssi),
                           score_connection_path=lambda d: rssi)

async def attempt(paths, cls):
    used.clear()
    manager = SimpleNamespace(
        shutdown=False, get_bluez_mgmt_ctl=lambda: None,
        async_scanner_devices_by_address=lambda a, c: paths,
        async_scanner_by_source=lambda s: next(p.scanner for p in paths if p.scanner.source == s),
        async_current_scanners=lambda: [],
        async_address_reachability_diagnostics=lambda *a: '')
    async def none(*a): return []
    with patch.object(wrappers, 'get_manager', lambda: manager), \
         patch('bleak_retry_connector.get_connected_devices', none):
        dev = paths[-1].ble_device
        return await establish_connection(cls, dev, 'X1', max_attempts=1)

async def main():
    unpinned = coordinator.BleakClientWithServiceCache
    Pinned = pinned.pinned_client_class(GL)
    ap, gl = path(AP, -84), path(GL, -92)
    # Reproduce the fault: GL's own device is passed, the stronger AP is used.
    await attempt([ap, gl], unpinned); assert used == [AP], used
    client = await attempt([ap, gl], Pinned)
    assert used == [GL] and client.pin_enforced, used
    for paths in ([ap], [ap, path(GL, -80, can=False)]):
        try: await attempt(paths, Pinned)
        except BleakError: assert used == []
        else: raise AssertionError('pin fell back to another scanner')
    print('PASS: fault reproduced unpinned; pin used; no fallback when hidden or full')
asyncio.run(main())
