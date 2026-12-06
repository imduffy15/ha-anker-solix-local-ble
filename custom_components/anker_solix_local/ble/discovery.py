"""Discovery uses BLEDevice objects to avoid hidden connection-time rescans."""

from dataclasses import dataclass, field
import sys
from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from .protocol import ADVERTISEMENT_UUID


def bluetooth_options(adapter: str | None = None) -> dict:
    return {"bluez": {"adapter": adapter}} if adapter and sys.platform.startswith("linux") else {}


@dataclass(frozen=True)
class DiscoveredDevice:
    device: BLEDevice = field(repr=False)
    advertisement: AdvertisementData = field(repr=False)

    @property
    def address(self) -> str:
        return self.device.address

    @property
    def name(self) -> str:
        return self.advertisement.local_name or self.device.name or ""

    @property
    def rssi(self) -> int:
        return self.advertisement.rssi

    @property
    def secure_capable(self) -> bool:
        data = self.advertisement.manufacturer_data.get(65535, b"")
        return len(data) >= 14 and data[0] == 1 and bool(data[13] & 4)


async def discover(
    *,
    timeout: float = 15,
    adapter: str | None = None,
    address: str | None = None,
    name: str | None = None,
) -> list[DiscoveredDevice]:
    if timeout <= 0:
        raise ValueError("Scan timeout must be positive")
    found = await BleakScanner.discover(
        timeout=timeout,
        return_adv=True,
        service_uuids=[ADVERTISEMENT_UUID],
        **bluetooth_options(adapter),
    )
    result = []
    for device, adv in found.values():
        item = DiscoveredDevice(device, adv)
        if address and item.address.casefold() != address.casefold():
            continue
        if name and item.name != name:
            continue
        result.append(item)
    return result
