"""Unit tests for the vendored BLE protocol, properties, readings, voltage, and Wi-Fi codecs."""

from __future__ import annotations

import ipaddress
import struct

import pytest

from custom_components.anker_solix_local.ble.errors import ProtocolError, WriteRejected
from custom_components.anker_solix_local.ble.properties import (
    ModbusMode,
    OperatingMode,
    Property,
    PropertyValue,
    property_payload,
    property_response,
    response_transaction,
)
from custom_components.anker_solix_local.ble.protocol import (
    MAX_FRAME,
    Frame,
    Framer,
    checksum,
    parse_tlvs,
    timestamp,
    tlv,
)
from custom_components.anker_solix_local.ble.readings import (
    READING_PROPERTIES,
    readings_from_properties,
)
from custom_components.anker_solix_local.ble.voltage import (
    CURRENT_KEYS,
    ELECTRICAL_KEYS,
    VOLTAGE_KEYS,
    decode_voltages,
)
from custom_components.anker_solix_local.ble.wifi import (
    WifiNetwork,
    check_response,
    decode_network_report,
    decode_scan_page,
    decode_ssid,
)


def test_tlv_roundtrip_and_errors() -> None:
    encoded = tlv(0xA1, b"abc") + tlv(0xA2, b"")
    assert parse_tlvs(encoded) == {0xA1: b"abc", 0xA2: b""}
    assert timestamp(123456) == tlv(0xA1, struct.pack("<I", 123456))

    with pytest.raises(ValueError):
        tlv(256, b"x")
    with pytest.raises(ValueError):
        tlv(0xA1, b"x" * 256)
    with pytest.raises(ProtocolError):
        parse_tlvs(b"\xa1")
    with pytest.raises(ProtocolError):
        parse_tlvs(b"\xa1\x05abc")
    with pytest.raises(ProtocolError):
        parse_tlvs(tlv(0xA1, b"1") + tlv(0xA1, b"2"))


def test_frame_encode_and_framer_fragmentation_and_coalescing() -> None:
    frame1 = Frame(function=0x12, opcode=0x0901, payload=b"\x01\x02\x03", encrypted=True)
    frame2 = Frame(
        function=0x0F,
        opcode=0x0029,
        payload=b"\xaa\xbb",
        encrypted=False,
        header_control=1,
    )
    wire1 = frame1.encode()
    wire2 = frame2.encode()
    assert checksum(wire1) == 0

    framer = Framer()
    # Feed byte-by-byte for frame1
    collected = []
    for byte in wire1:
        collected.extend(framer.feed(bytes((byte,))))
    assert collected == [frame1]

    # Coalesced frames in a single notification
    assert framer.feed(wire1 + wire2) == [frame1, frame2]


def test_frame_and_framer_validation_errors() -> None:
    with pytest.raises(ValueError):
        Frame(256, 1, b"").encode()
    with pytest.raises(ValueError):
        Frame(1, 0x4001, b"").encode()
    with pytest.raises(ValueError):
        Frame(1, 1, b"x" * MAX_FRAME).encode()
    with pytest.raises(ValueError):
        Frame(1, 1, b"", header_control=256).encode()

    framer = Framer()
    # Bad header
    with pytest.raises(ProtocolError, match="header"):
        framer.feed(b"\x00\x00\x0a\x00")
    # Bad length (<10)
    with pytest.raises(ProtocolError, match="length"):
        framer.feed(b"\xff\x09\x05\x00")
    # Bad length (>MAX_FRAME)
    with pytest.raises(ProtocolError, match="length"):
        framer.feed(b"\xff\x09" + (MAX_FRAME + 1).to_bytes(2, "little"))
    # Bad version
    bad_ver = bytearray(Frame(1, 1, b"hi").encode())
    bad_ver[4] = 2
    bad_ver[-1] = checksum(bytes(bad_ver[:-1]))
    with pytest.raises(ProtocolError, match="version"):
        framer.feed(bytes(bad_ver))
    # Bad checksum
    bad_crc = bytearray(Frame(1, 1, b"hi").encode())
    bad_crc[-1] ^= 0xFF
    with pytest.raises(ProtocolError, match="checksum"):
        framer.feed(bytes(bad_crc))
    # Buffer was cleared after error, so next valid frame decodes cleanly
    valid = Frame(1, 1, b"ok")
    assert framer.feed(valid.encode()) == [valid]


def test_property_validation_encoding_and_values() -> None:
    assert ModbusMode.TCP == 1
    assert OperatingMode.TIME_OF_USE == 1

    with pytest.raises(ValueError):
        Property(-1, 1)
    with pytest.raises(ValueError):
        Property(1, 256)
    with pytest.raises(ValueError):
        Property(1, 1, mode=256)

    p1 = Property(0x0208, 1)
    p2 = Property(0x0001, 2)
    p3 = Property(0x0057, 3)
    p0 = Property(0xF009, 0)
    assert p1.encode_value(5) == b"\x05"
    assert p2.encode_value(500) == (500).to_bytes(2, "little")
    assert p3.encode_value(0x01020304) == b"\x04\x03\x02\x01"
    assert p0.encode_value(b"UTC") == b"UTC"

    with pytest.raises(ValueError):
        p1.encode_value(True)
    with pytest.raises(ValueError):
        p1.encode_value(256)
    with pytest.raises(ValueError):
        p2.encode_value(b"\x01")
    with pytest.raises(ValueError):
        p0.encode_value(123)

    pv = PropertyValue(p3, b"\x01\x02\x00\xc0")
    assert pv.as_ipv4() == ipaddress.IPv4Address("192.0.2.1")
    assert PropertyValue(p0, b"hello").as_text() == "hello"
    assert PropertyValue(p2, b"\xfe\xff").as_int(signed=True) == -2
    with pytest.raises(ValueError):
        PropertyValue(p1, b"\x01").as_ipv4()


def test_property_payload_and_response() -> None:
    prop = Property(0x0001, 2, mode=2)
    with pytest.raises(ValueError):
        property_payload(256, prop)

    read_req = property_payload(7, prop)
    assert parse_tlvs(read_req)[0xA4] == b"\x02\x01\x00\x02"
    write_req = property_payload(7, prop, 25)
    assert parse_tlvs(write_req)[0xA4] == b"\x02\x01\x00\x19\x00"

    good_read = (
        b"\x00"
        + tlv(0xA1, b"\x21")
        + tlv(0xA2, b"\x01\x07")
        + tlv(0xA3, b"\x01\x01")
        + tlv(0xA4, b"\x02\x01\x00\x02\x19\x00")
    )
    assert response_transaction(good_read) == 7
    assert response_transaction(b"\x00") is None
    res = property_response(good_read, 7, prop)
    assert isinstance(res, PropertyValue) and res.as_int() == 25

    good_write = (
        b"\x00"
        + tlv(0xA1, b"\x21")
        + tlv(0xA2, b"\x01\x07")
        + tlv(0xA3, b"\x01\x01")
        + tlv(0xA4, b"\x02\x01\x00\x06")
    )
    assert property_response(good_write, 7, prop, write=True) == 6

    rejected_write = (
        b"\x00"
        + tlv(0xA1, b"\x21")
        + tlv(0xA2, b"\x01\x07")
        + tlv(0xA3, b"\x01\x01")
        + tlv(0xA4, b"\x02\x01\x00\x02")
    )
    with pytest.raises(WriteRejected) as exc_info:
        property_response(rejected_write, 7, prop, write=True)
    assert exc_info.value.code == 1 and exc_info.value.status == 2

    # Failure status, mismatched transaction, mismatched type/mode/length
    with pytest.raises(ProtocolError):
        property_response(b"\x01" + good_read[1:], 7, prop)
    with pytest.raises(ProtocolError):
        property_response(good_read, 8, prop)
    bad_mode = good_read.replace(b"\x02\x01\x00\x02\x19\x00", b"\x02\x01\x00\x01\x19\x00")
    with pytest.raises(ProtocolError):
        property_response(bad_mode, 7, prop)
    bad_type = good_read.replace(b"\x02\x01\x00\x02\x19\x00", b"\x01\x01\x00\x02\x19\x00")
    with pytest.raises(ProtocolError):
        property_response(bad_type, 7, prop)
    bad_len = (
        b"\x00"
        + tlv(0xA1, b"\x21")
        + tlv(0xA2, b"\x01\x07")
        + tlv(0xA3, b"\x01\x01")
        + tlv(0xA4, b"\x02\x01\x00\x02\x19")
    )
    with pytest.raises(ProtocolError):
        property_response(bad_len, 7, prop)


def test_readings_from_properties() -> None:
    props: list[PropertyValue] = []
    for p in READING_PROPERTIES:
        if p.code == 0x0005:  # soc_percent * 10
            raw = (855).to_bytes(2, "little")
        elif p.code == 0x003A:  # signed battery_power_w
            raw = (-450).to_bytes(2, "little", signed=True)
        elif p.data_type == 5:  # float
            raw = struct.pack("<f", 1234.5)
        else:  # uint32 power flows
            raw = (420).to_bytes(4, "little")
        props.append(PropertyValue(p, raw))

    readings = readings_from_properties(props)
    assert readings.soc_percent == 85.5
    assert readings.battery_power_w == -450
    assert readings.solar_power_w == pytest.approx(1234.5)
    assert readings.solar_to_load_power == 420
    assert readings.ev_charger_power == 420

    # Partial reading retains None for missing fields
    partial = readings_from_properties(
        [PropertyValue(Property(0x34, 3, 1), (420).to_bytes(4, "little"))]
    )
    assert partial.solar_to_load_power == 420 and partial.battery_power_w is None

    # Error paths: unknown code, duplicate, bad float length, NaN, out-of-range SOC, bad int length
    with pytest.raises(ProtocolError, match="Unknown"):
        readings_from_properties([PropertyValue(Property(0x9999, 2, 1), b"\x00\x00")])
    with pytest.raises(ProtocolError, match="Duplicate"):
        readings_from_properties([props[0], props[0]])
    with pytest.raises(ProtocolError, match="float"):
        readings_from_properties([PropertyValue(Property(0x0032, 5, 1), b"\x00\x00")])
    with pytest.raises(ProtocolError, match="Non-finite"):
        readings_from_properties(
            [PropertyValue(Property(0x0032, 5, 1), struct.pack("<f", float("nan")))]
        )
    with pytest.raises(ProtocolError, match="SOC"):
        readings_from_properties(
            [PropertyValue(Property(0x0005, 2, 1), (1001).to_bytes(2, "little"))]
        )
    with pytest.raises(ProtocolError, match="integer"):
        readings_from_properties([PropertyValue(Property(0x003A, 8, 1), b"\x01\x02\x03")])


def test_decode_voltages_pcs_and_battery_packs() -> None:
    record = bytes.fromhex("a21d04") + bytes(16) + bytes.fromhex("f908b0febd078900db076b00")
    packet = bytes.fromhex("a10131") + record
    expected = {
        **dict(zip(VOLTAGE_KEYS, (229.7, 198.1, 201.1), strict=True)),
        **dict(zip(CURRENT_KEYS, (-3.36, 1.37, 1.07), strict=True)),
    }
    assert decode_voltages(packet) == expected
    assert decode_voltages(bytes.fromhex("a10131")) == dict.fromkeys(ELECTRICAL_KEYS)
    assert decode_voltages(bytes.fromhex("a10131a20107")) == dict.fromkeys(ELECTRICAL_KEYS)

    # Dynamic battery pack keyed by serial
    pack = bytes.fromhex("a31506") + b"TESTPACK00000001" + bytes.fromhex("80110300")
    decoded = decode_voltages(packet + pack)
    assert decoded["pack_testpack00000001_voltage"] == 448.0
    assert decoded["pack_testpack00000001_current_raw"] == 0.03

    # Invalid payloads
    bad_pack_serial = bytes.fromhex("a31506") + b"\xff" * 16 + bytes.fromhex("80110300")
    bad_pack_neg_v = bytes.fromhex("a31506") + b"TESTPACK00000002" + bytes.fromhex("ffff0300")
    for invalid in (
        b"",
        packet[:-1],
        packet + record,
        packet + b"\xa3",
        packet[:22] + b"\xff\xff" + packet[24:],
        packet + pack + pack,
        packet + bad_pack_serial,
        packet + bad_pack_neg_v,
    ):
        with pytest.raises(ProtocolError):
            decode_voltages(invalid)


def test_wifi_codecs() -> None:
    check_response(b"\x00", "op")
    with pytest.raises(ProtocolError):
        check_response(b"", "op")
    with pytest.raises(ProtocolError):
        check_response(b"\x02", "op")

    assert decode_ssid(b"\x00" + tlv(0xA1, b"MyHomeWiFi")) == "MyHomeWiFi"
    assert decode_ssid(b"\x00" + tlv(0xA1, b"")) is None
    with pytest.raises(ProtocolError):
        decode_ssid(b"\x00")
    with pytest.raises(ProtocolError):
        decode_ssid(b"\x00" + tlv(0xA1, b"x" * 33))

    entry = (
        tlv(0xA1, b"Office")
        + tlv(0xA2, (-55).to_bytes(1, signed=True))
        + tlv(0xA3, b"\x03")
        + tlv(0xA4, b"\x04")
    )
    nets, final = decode_scan_page(b"\x00" + entry)
    assert not final and nets == [WifiNetwork("Office", -55, 3, 4)]
    nets_end, final_end = decode_scan_page(b"\x05")
    assert final_end and nets_end == []
    with pytest.raises(ProtocolError):
        decode_scan_page(b"\x01")
    with pytest.raises(ProtocolError):
        decode_scan_page(b"\x00" + tlv(0xA1, b"Bad"))

    assert decode_network_report(tlv(0xA1, b"\x01") + tlv(0xA3, b"\x00")) == {
        "wifi_connected": True,
        "cloud_connected": False,
    }
    assert decode_network_report(tlv(0xA1, b"\x02")) == {}
