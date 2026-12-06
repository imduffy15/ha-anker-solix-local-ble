"""Bluetooth client restricted to one scanner.

Home Assistant's wrapper keeps only the address of the BLEDevice it is given and
re-selects a path by RSSI score, so passing a proxy's own BLEDevice does not pin
the connection. This overrides that selection; it has no fallback path.
"""

from typing import Any

from bleak import BleakError
import bleak_retry_connector


def pinned_client_class(source: str) -> type[bleak_retry_connector.BleakClientWithServiceCache]:
    """Return a client class that only connects through the scanner ``source``."""
    target_source = source.strip().upper()
    base_cls: Any = bleak_retry_connector.BleakClientWithServiceCache

    class PinnedClient(base_cls):
        # Stays False if a future habluetooth stops calling the override.
        pin_enforced = False

        def __init__(self, address_or_ble_device: Any, *args: Any, **kwargs: Any) -> None:
            super().__init__(address_or_ble_device, *args, **kwargs)
            self._pinned_address = getattr(address_or_ble_device, "address", address_or_ble_device)

        def _async_get_best_available_backend_and_device(self, manager: Any) -> Any:
            self.pin_enforced = True
            for path in manager.async_scanner_devices_by_address(self._pinned_address, True):
                if str(path.scanner.source).strip().upper() != target_source:
                    continue
                # Provided at runtime by habluetooth's HaBleakClientWrapper base class.
                backend = self._async_get_backend_for_ble_device(
                    manager, path.scanner, path.ble_device
                )
                if backend:
                    return backend
                raise BleakError("The pinned Bluetooth proxy cannot accept a connection")
            raise BleakError("X1 is not visible through the pinned Bluetooth proxy")

    return PinnedClient
