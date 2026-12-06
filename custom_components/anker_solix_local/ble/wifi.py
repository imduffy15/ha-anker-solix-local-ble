"""Wi-Fi scan results and connection status."""

from dataclasses import dataclass
from datetime import datetime

from .errors import ProtocolError
from .protocol import parse_tlvs


@dataclass(frozen=True)
class WifiNetwork:
    ssid: str
    rssi: int
    authentication: int
    encryption: int


@dataclass(frozen=True)
class WifiStatus:
    """SSID plus the latest connection reports from the current BLE session.

    None means unreported. An accepted configuration and a stored SSID do not
    prove connectivity. ``reported_at`` dates the most recent network report,
    not the SSID query. Reconnecting clears all cached connection reports.
    """

    ssid: str | None = None
    wifi_connected: bool | None = None
    cloud_connected: bool | None = None
    credentials_accepted: bool | None = None
    connection_result: int | None = None
    reported_at: datetime | None = None


def check_response(payload: bytes, operation: str) -> None:
    if not payload:
        raise ProtocolError(f"Missing {operation} response")
    if payload[0] != 0:
        raise ProtocolError(f"{operation} rejected (status {payload[0]})")


def decode_ssid(payload: bytes) -> str | None:
    check_response(payload, "Wi-Fi information query")
    fields = parse_tlvs(payload[1:])
    ssid = fields.get(0xA1)
    if ssid is None or len(ssid) > 32:
        raise ProtocolError("Missing or invalid Wi-Fi SSID")
    return ssid.decode("utf-8", errors="replace") or None


def decode_scan_page(payload: bytes) -> tuple[list[WifiNetwork], bool]:
    """Repeated A1/A2/A3/A4 records; status 5 marks the last response packet."""
    if not payload or payload[0] not in (0, 5):
        check_response(payload, "Wi-Fi scan results")
    final = payload[0] == 5
    data = payload[1:]
    networks = []
    while data:
        values = []
        for tag in (0xA1, 0xA2, 0xA3, 0xA4):
            if len(data) < 2 or data[0] != tag or len(data) < data[1] + 2:
                raise ProtocolError("Truncated or invalid Wi-Fi scan record")
            size = data[1]
            values.append(data[2 : 2 + size])
            data = data[2 + size :]
        ssid, rssi, authentication, encryption = values
        if len(ssid) > 32 or any(len(v) != 1 for v in values[1:]):
            raise ProtocolError("Invalid Wi-Fi scan field length")
        networks.append(
            WifiNetwork(
                ssid.decode("utf-8", errors="replace"),
                int.from_bytes(rssi, signed=True),
                authentication[0],
                encryption[0],
            )
        )
    return networks, final


def decode_network_report(payload: bytes) -> dict[str, bool]:
    """Network report: A1 Wi-Fi link, A2 Ethernet link, A3 server link."""
    fields = parse_tlvs(payload)
    values = {}
    for tag, name in ((0xA1, "wifi_connected"), (0xA3, "cloud_connected")):
        raw = fields.get(tag)
        if raw in (b"\x00", b"\x01"):
            values[name] = raw == b"\x01"
    return values
