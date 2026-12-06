"""Unit tests for Transport, Session ECDH handshake, and SolixClient."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
import pytest

from custom_components.anker_solix_local.ble.client import SolixClient
from custom_components.anker_solix_local.ble.errors import (
    AuthenticationError,
    DisconnectedError,
    ProtocolError,
    RequestTimeout,
)
from custom_components.anker_solix_local.ble.properties import Property, PropertyValue
from custom_components.anker_solix_local.ble.protocol import (
    BOOTSTRAP_IV,
    BOOTSTRAP_KEY,
    NOTIFY_UUID,
    SERVICE_UUID,
    WRITE_UUID,
    Frame,
    parse_tlvs,
    tlv,
)
from custom_components.anker_solix_local.ble.session import Session
from custom_components.anker_solix_local.ble.transport import Transport
from tests.conftest import encrypt_frame


def _make_ble_client(*, write_props: list[str] | None = None, max_wo: int = 244, mtu: int = 247):
    props = ["write-without-response"] if write_props is None else write_props
    char = SimpleNamespace(properties=props, max_write_without_response_size=max_wo)
    services = SimpleNamespace(
        get_service=lambda uuid: object() if uuid == SERVICE_UUID else None,
        get_characteristic=lambda uuid: char if uuid == WRITE_UUID else None,
    )
    return SimpleNamespace(
        is_connected=True,
        services=services,
        mtu_size=mtu,
        start_notify=AsyncMock(),
        disconnect=AsyncMock(),
        write_gatt_char=AsyncMock(),
    )


async def test_transport_request_timeout_override_and_chunking() -> None:
    ble = _make_ble_client(max_wo=20)
    transport = Transport(ble, timeout=0.02, chunk_size=244)
    chunks_written: list[bytes] = []
    response = encrypt_frame(0x0F, 0x0822, b"\x00")

    async def write_gatt(_char, chunk, *, response: bool):
        assert response is False
        chunks_written.append(chunk)
        # Send response after final chunk
        if len(b"".join(chunks_written)) >= 30:
            asyncio.get_running_loop().call_later(
                0.03, transport.notify, None, bytearray(response_bytes)
            )

    response_bytes = response
    ble.write_gatt_char = write_gatt

    reply = await transport.request(0x0F, 0x22, b"x" * 24, timeout=0.2)
    assert reply == b"\x00"
    assert len(chunks_written) >= 2
    assert transport.timeout == 0.02


async def test_transport_error_paths_fail_closed() -> None:
    with pytest.raises(ValueError):
        Transport(_make_ble_client(), timeout=0)
    with pytest.raises(ValueError):
        Transport(_make_ble_client(), chunk_size=300)

    ble = _make_ble_client()
    transport = Transport(ble, timeout=0.02)
    with pytest.raises(ValueError):
        transport.set_keys(b"short", b"short")
    with pytest.raises(ValueError):
        await transport.request(1, 1, b"", timeout=0)
    with pytest.raises(ValueError):
        await transport.request(1, 0x4801, b"")

    # Timeout closes transport and raises RequestTimeout
    with pytest.raises(RequestTimeout):
        await transport.request(0x12, 0x0101, b"hi")
    assert transport.closed
    with pytest.raises(DisconnectedError):
        await transport.request(0x12, 0x0101, b"hi")

    # Unencrypted matching response closes transport with ProtocolError
    ble2 = _make_ble_client()
    transport2 = Transport(ble2, timeout=0.2)

    async def send_plain(*_args, **_kwargs):
        plain = encrypt_frame(1, 0x0801, b"\x00", encrypted=False)
        transport2.notify(None, bytearray(plain))

    ble2.write_gatt_char = send_plain
    with pytest.raises(ProtocolError):
        await transport2.request(1, 1, b"hi")
    assert transport2.closed

    # Corrupt AES-GCM tag closes transport
    ble3 = _make_ble_client()
    transport3 = Transport(ble3, timeout=0.2)

    async def send_bad_tag(*_args, **_kwargs):
        bad = Frame(1, 0x0801, b"\x00" * 20, encrypted=True).encode()
        transport3.notify(None, bytearray(bad))

    ble3.write_gatt_char = send_bad_tag
    with pytest.raises(ProtocolError):
        await transport3.request(1, 1, b"hi")
    assert transport3.closed

    # Missing write characteristic / non-writable characteristic
    ble4 = _make_ble_client(write_props=[])
    with pytest.raises(ProtocolError, match="not writable"):
        await Transport(ble4).request(1, 1, b"hi")


async def test_session_full_ecdh_handshake_and_auth() -> None:
    ble = _make_ble_client()
    transport = Transport(ble, timeout=1.0)
    session = Session(transport, "owner-uid-42")
    device_priv = ec.generate_private_key(ec.SECP256R1())
    device_pub = device_priv.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )[1:]

    state = {"key": BOOTSTRAP_KEY, "iv": BOOTSTRAP_IV}

    async def fake_device(_char, data, *, response):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        from custom_components.anker_solix_local.ble.protocol import AAD, Framer

        wire = Framer().feed(data)[0]
        plain = AESGCM(state["key"]).decrypt(state["iv"], wire.payload, AAD)
        op = wire.opcode
        if op == 1:
            reply_payload = b"\x00"
        elif op == 3:
            reply_payload = b"\x00" + tlv(0xA5, b"\x01") + tlv(0xA6, b"\x40")
        elif op == 0x29:
            reply_payload = b"\x00" + tlv(0xA1, b"A5102")
        elif op == 5:
            reply_payload = b"\x00"
        elif op == 0x21:
            client_pub = parse_tlvs(plain)[0xA1]
            peer = ec.EllipticCurvePublicKey.from_encoded_point(
                ec.SECP256R1(), b"\x04" + client_pub
            )
            shared = device_priv.exchange(ec.ECDH(), peer)
            reply_payload = b"\x00" + tlv(0xA1, device_pub)
            # Encrypt 0x0821 with bootstrap key, then switch to session key
            frame = encrypt_frame(1, op | 0x0800, reply_payload, key=state["key"], iv=state["iv"])
            state["key"], state["iv"] = shared[:16], shared[16:28]
            transport.notify(None, bytearray(frame))
            return
        elif op in (0x22, 0x27):
            reply_payload = b"\x00"
        else:
            raise AssertionError(f"Unexpected opcode {op:#x}")
        frame = encrypt_frame(1, op | 0x0800, reply_payload, key=state["key"], iv=state["iv"])
        transport.notify(None, bytearray(frame))

    ble.write_gatt_char = fake_device
    info = await session.handshake()
    assert info.authentication_type == 1
    await session.authenticate()
    assert session.authenticated

    # Double handshake rejected
    with pytest.raises(ProtocolError):
        await session.handshake()


async def test_session_rejects_bad_auth_and_missing_handshake() -> None:
    transport = SimpleNamespace(request=AsyncMock(return_value=b"\x01"))
    session = Session(transport, "owner-uid")  # type: ignore[arg-type]
    with pytest.raises(ProtocolError, match="Handshake required"):
        await session.authenticate()
    session.info = SimpleNamespace(capabilities={}, basic_info={}, authentication_type=1)  # type: ignore[assignment]
    with pytest.raises(AuthenticationError):
        await session.authenticate()


async def test_solix_client_connect_cleanup_and_delayed_disconnect() -> None:
    ble1 = _make_ble_client()
    ble1.services = SimpleNamespace(get_service=lambda _u: None)
    ble1.disconnect = AsyncMock(side_effect=RuntimeError("cleanup error must not mask root cause"))

    async def factory_missing_service(_dev, _cb):
        return ble1

    client = SolixClient(
        "AA:BB:CC:DD:EE:FF",
        user_id="uid",
        connection_factory=factory_missing_service,
        settle_seconds=0,
    )
    with pytest.raises(ProtocolError, match="Anker service missing"):
        await client.connect()
    assert not client.connected

    # Delayed disconnect callback from an older BLE object must NOT close a newer connection
    client._ble = SimpleNamespace(is_connected=True)
    client._session = SimpleNamespace(authenticated=True)  # type: ignore[assignment]
    client._transport = SimpleNamespace(closed=False, close=Mock())  # type: ignore[assignment]
    client._disconnected(object())
    assert client.connected
    client._disconnected(client._ble)
    assert not client.connected
    client._transport.close.assert_called_once()


async def test_solix_client_verified_settings_and_wifi_flows() -> None:
    client = object.__new__(SolixClient)
    client._operation_lock = asyncio.Lock()
    client._wifi_status = SimpleNamespace()  # type: ignore[assignment]
    values = {1: b"\x14\x00", 3: b"\x01\x00"}
    writes: list[tuple[int, bytes]] = []

    async def prop(p, value=None):
        if value is None:
            return PropertyValue(p, values[p.code])
        writes.append((p.code, value))
        values[p.code] = value
        return 6

    client._property = prop  # type: ignore[method-assign]
    reserve = Property(1, 2)
    charging = Property(3, 2)

    # No-op when values already match
    await client.set_verified_settings([(reserve, 20), (charging, 1)])
    assert writes == []

    # Changed values written once and verified
    # Already-equal settings skip both writes AND redundant verification reads
    reads: list[int] = []
    values = {1: b"\x14\x00", 3: b"\x01\x00"}
    writes: list[tuple[int, bytes]] = []

    async def fake_prop_with_reads(p, value=None):
        if value is None:
            reads.append(p.code)
            return PropertyValue(p, values[p.code])
        writes.append((p.code, value))
        values[p.code] = value
        return 6

    client._property = fake_prop_with_reads  # type: ignore[method-assign]
    same = await client.set_verified_settings([(reserve, 20), (charging, 1)])
    assert writes == []
    assert reads == [1, 3]
    assert [v.as_int() for v in same] == [20, 1]

    reads.clear()
    await client.set_verified_settings([(reserve, 21), (charging, 0)])
    assert writes == [(1, b"\x15\x00"), (3, b"\x00\x00")]
    assert reads == [1, 3, 1, 3]

    # Mid-group failure is never replayed or rolled back
    writes.clear()

    async def fail_first(p, value=None):
        if value is None:
            return PropertyValue(p, values[p.code])
        writes.append((p.code, value))
        raise TimeoutError("sensitive payload must not be logged")

    client._property = fail_first  # type: ignore[method-assign]
    with pytest.raises(TimeoutError):
        await client.set_verified_settings([(reserve, 22), (charging, 1)])
    assert len(writes) == 1

    # Readback mismatch raises ProtocolError
    async def mismatch(p, value=None):
        if value is None:
            return PropertyValue(p, b"\x14\x00")
        return 6

    client._property = mismatch  # type: ignore[method-assign]
    with pytest.raises(ProtocolError, match="readback differs"):
        await client.set_verified_settings([(reserve, 22)])

    # Scan Wi-Fi payload check
    client._require_session = Mock()  # type: ignore[method-assign]
    client._session = SimpleNamespace(identity=lambda: b"identity")  # type: ignore[assignment]
    client._transport = SimpleNamespace(  # type: ignore[assignment]
        request=AsyncMock(side_effect=[b"\x00", b"\x05"])
    )
    assert await client.scan_wifi(timeout=40) == []
    first = client._transport.request.await_args_list[0]
    assert first.args == (15, 0x22, b"identity") and first.kwargs["timeout"] == 40

    # Configure Wi-Fi validation rejects invalid SSID/password before touching transport
    with pytest.raises(ValueError, match="SSID"):
        await client.configure_wifi("", "secret")
    with pytest.raises(ValueError, match="SSID"):
        await client.configure_wifi("a\x00b", "secret")
    with pytest.raises(ValueError, match="password"):
        await client.configure_wifi("MyNet", "x" * 65)

    # Notification updates WifiStatus
    from custom_components.anker_solix_local.ble.wifi import WifiStatus

    client._wifi_status = WifiStatus()
    client._notification(Frame(0x0F, 0x29, tlv(0xA1, b"\x01") + tlv(0xA3, b"\x01")))
    assert client._wifi_status.wifi_connected is True
    assert client._wifi_status.cloud_connected is True
    assert client._wifi_status.reported_at is not None
    client._notification(Frame(0x0F, 0x824, b"\x00"))
    assert client._wifi_status.credentials_accepted is True
    assert client._wifi_status.connection_result == 0


def test_solix_client_constructor_validation_and_public_api() -> None:
    for kwargs in (
        {"timeout": 0},
        {"connect_timeout": 0},
        {"settle_seconds": -1},
        {"chunk_size": 0},
        {"chunk_size": 245},
        {"user_id": ""},
    ):
        defaults = {"user_id": "uid", "connection_factory": AsyncMock()}
        defaults.update(kwargs)
        with pytest.raises(ValueError):
            SolixClient("AA:BB:CC:DD:EE:FF", **defaults)  # type: ignore[arg-type]

    for method in (
        "connect",
        "disconnect",
        "read_property",
        "read_properties",
        "read_voltages",
        "set_verified_settings",
        "scan_wifi",
        "get_wifi_status",
        "configure_wifi",
    ):
        assert callable(getattr(SolixClient, method, None)), f"Missing SolixClient.{method}"
    assert NOTIFY_UUID and SERVICE_UUID and WRITE_UUID


async def test_solix_client_end_to_end_connect_read_wifi_and_disconnect() -> None:
    """Exercise full SolixClient lifecycle over an encrypted mock GATT peer."""
    from unittest.mock import patch

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from custom_components.anker_solix_local.ble.protocol import AAD, Framer

    ble = _make_ble_client()
    notify_cb = None

    async def start_notify(_uuid, cb):
        nonlocal notify_cb
        notify_cb = cb

    ble.start_notify = start_notify
    device_priv = ec.generate_private_key(ec.SECP256R1())
    device_pub = device_priv.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )[1:]
    state = {"key": BOOTSTRAP_KEY, "iv": BOOTSTRAP_IV}

    async def fake_peer(_char, data, *, response):
        wire = Framer().feed(data)[0]
        plain = AESGCM(state["key"]).decrypt(state["iv"], wire.payload, AAD)
        fn, op = wire.function, wire.opcode
        if fn == 1 and op in (1, 5, 0x22, 0x27):
            reply = b"\x00"
        elif fn == 1 and op == 3:
            reply = b"\x00" + tlv(0xA5, b"\x01") + tlv(0xA6, b"\x40")
        elif fn == 1 and op == 0x29:
            reply = b"\x00" + tlv(0xA1, b"A5102")
        elif fn == 1 and op == 0x21:
            client_pub = parse_tlvs(plain)[0xA1]
            peer = ec.EllipticCurvePublicKey.from_encoded_point(
                ec.SECP256R1(), b"\x04" + client_pub
            )
            shared = device_priv.exchange(ec.ECDH(), peer)
            frame = encrypt_frame(
                1, op | 0x0800, b"\x00" + tlv(0xA1, device_pub), key=state["key"], iv=state["iv"]
            )
            state["key"], state["iv"] = shared[:16], shared[16:28]
            assert notify_cb is not None
            notify_cb(None, bytearray(frame))
            return
        elif fn == 0x12 and op == 0x101:
            tlvs = parse_tlvs(plain)
            tx = tlvs[0xA2][1]
            req = tlvs[0xA4]
            reply = (
                b"\x00"
                + tlv(0xA1, b"\x21")
                + tlv(0xA2, bytes((1, tx)))
                + tlv(0xA3, b"\x01\x01")
                + tlv(0xA4, req + b"\x14\x00")
            )
        elif fn == 0x12 and op == 0x0132:
            reply = bytes.fromhex("a10131")
        elif fn == 0x0F and op == 0x2A:
            reply = b"\x00" + tlv(0xA1, b"InverterNet")
        elif fn == 0x0F and op in (0x59, 0x24):
            reply = b"\x00"
        else:
            raise AssertionError(f"Unhandled {fn:#x}/{op:#x}")
        frame = encrypt_frame(fn, op | 0x0800, reply, key=state["key"], iv=state["iv"])
        assert notify_cb is not None
        notify_cb(None, bytearray(frame))

    ble.write_gatt_char = fake_peer

    async def factory(_dev, _cb):
        return ble

    client = SolixClient(
        "AA:BB:CC:DD:EE:FF",
        user_id="uid-live",
        connection_factory=factory,
        settle_seconds=0,
        timeout=1.0,
    )
    await client.connect()
    assert client.connected
    # Re-calling connect when already connected is a no-op
    await client.connect()

    val = await client.read_property(Property(1, 2, 2))
    assert val.as_int() == 20
    vals = await client.read_properties([Property(1, 2, 2), Property(3, 2, 2)])
    assert [v.as_int() for v in vals] == [20, 20]
    volts = await client.read_voltages()
    assert volts.inverter_ac_voltage is None
    assert volts.packs == ()

    status = await client.get_wifi_status()
    assert status.ssid == "InverterNet"

    with patch("custom_components.anker_solix_local.ble.client.asyncio.sleep", AsyncMock()):
        prov = await client.configure_wifi("NewSSID", "NewPass123")
    assert prov.credentials_accepted is True

    await client.disconnect()
    assert not client.connected
    with pytest.raises(DisconnectedError):
        await client.read_property(Property(1, 2, 2))


async def test_solix_client_enforces_connect_timeout() -> None:
    async def hang(_dev, _cb):
        await asyncio.sleep(5)

    client = SolixClient(
        "AA:BB:CC:DD:EE:FF",
        user_id="uid-live",
        connection_factory=hang,
        connect_timeout=0.05,
        settle_seconds=0,
    )
    with pytest.raises(TimeoutError):
        await client.connect()
    assert not client.connected
