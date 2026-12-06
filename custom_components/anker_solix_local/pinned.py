"""Bluetooth client restricted to one scanner.

Home Assistant's wrapper keeps only the address of the BLEDevice it is given and
re-selects a path by RSSI score, so passing a proxy's own BLEDevice does not pin
the connection. This overrides that selection; it has no fallback path.
"""
from bleak import BleakError
from bleak_retry_connector import BleakClientWithServiceCache


def pinned_client_class(source):
    """Return a client class that only connects through the scanner ``source``."""

    class PinnedClient(BleakClientWithServiceCache):
        # Stays False if a future habluetooth stops calling the override.
        pin_enforced = False

        def __init__(self, address_or_ble_device, *args, **kwargs):
            super().__init__(address_or_ble_device, *args, **kwargs)
            self._pinned_address = getattr(
                address_or_ble_device, "address", address_or_ble_device)

        def _async_get_best_available_backend_and_device(self, manager):
            self.pin_enforced = True
            for path in manager.async_scanner_devices_by_address(self._pinned_address, True):
                if path.scanner.source != source:
                    continue
                backend = self._async_get_backend_for_ble_device(
                    manager, path.scanner, path.ble_device)
                if backend:
                    return backend
                raise BleakError("The pinned Bluetooth proxy cannot accept a connection")
            raise BleakError("X1 is not visible through the pinned Bluetooth proxy")

    return PinnedClient
