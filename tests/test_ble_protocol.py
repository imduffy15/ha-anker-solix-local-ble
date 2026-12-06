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
    BATTERY_PROPERTY,
    OTHER_READING_PROPERTIES,
    READING_PROPERTIES,
    Readings,
    readings_from_properties,
)
from custom_components.anker_solix_local.ble.voltage import (
    ElectricalReadings,
    PackElectrical,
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
    collected = []
    for byte in wire1:
        collected.extend(framer.feed(bytes((byte,))))
    assert collected == [frame1]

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
    with pytest.raises(ProtocolError, match="header"):
        framer.feed(b"\x00\x00\x0a\x00")
    with pytest.raises(ProtocolError, match="length"):
        framer.feed(b"\xff\x09\x05\x00")
    with pytest.raises(ProtocolError, match="length"):
        framer.feed(b"\xff\x09" + (MAX_FRAME + 1).to_bytes(2, "little"))
    bad_ver = bytearray(Frame(1, 1, b"hi").encode())
    bad_ver[4] = 2
    bad_ver[-1] = checksum(bytes(bad_ver[:-1]))
    with pytest.raises(ProtocolError, match="version"):
        framer.feed(bytes(bad_ver))
    bad_crc = bytearray(Frame(1, 1, b"hi").encode())
    bad_crc[-1] ^= 0xFF
    with pytest.raises(ProtocolError, match="checksum"):
        framer.feed(bytes(bad_crc))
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


def test_readings_from_properties_and_derived_power_flows() -> None:
    assert BATTERY_PROPERTY.code == 0x003A
    assert BATTERY_PROPERTY not in OTHER_READING_PROPERTIES
    assert len(OTHER_READING_PROPERTIES) + 1 == len(READING_PROPERTIES)

    flow_values = {
        0x0034: 500,  # solar_to_load
        0x0036: 800,  # solar_to_battery
        0x0038: 250,  # solar_to_grid
        0x003C: 100,  # battery_to_load
        0x003E: 50,  # battery_to_grid
        0x0042: 200,  # grid_to_battery
        0x0044: 300,  # grid_to_load
        0x009F: 150,  # ev_charger
        0x00A1: 50,  # solar_to_ev
        0x00A3: 75,  # grid_to_ev
        0x00A5: 25,  # battery_to_ev
    }
    props: list[PropertyValue] = []
    for p in READING_PROPERTIES:
        if p.code == 0x0005:
            raw = (855).to_bytes(2, "little")
        elif p.code == 0x003A:
            raw = (-450).to_bytes(2, "little", signed=True)
        elif p.data_type == 5:
            raw = struct.pack("<f", 1234.5)
        else:
            raw = flow_values[p.code].to_bytes(4, "little")
        props.append(PropertyValue(p, raw))

    readings = readings_from_properties(props)
    assert readings.soc_percent == 85.5
    assert readings.battery_power_w == -450
    assert readings.solar_power_w == pytest.approx(1234.5)
    assert readings.grid_import_power == 300 + 200 + 75
    assert readings.grid_export_power == 250 + 50
    assert readings.battery_charge_power == 800 + 200
    assert readings.battery_discharge_power == 100 + 50 + 25
    assert readings.battery_net_power == 1000 - 175

    # Missing any constituent flow yields None (never assumed zero)
    partial = Readings(solar_to_battery_power=500, grid_to_battery_power=None)
    assert partial.battery_charge_power is None
    assert partial.battery_net_power is None
    assert partial.grid_import_power is None
    assert partial.grid_export_power is None

    # Error paths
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
    expected = ElectricalReadings(
        inverter_ac_voltage=229.7,
        inverter_ac_current_raw=-3.36,
        pv1_voltage=198.1,
        pv1_current=1.37,
        pv2_voltage=201.1,
        pv2_current=1.07,
        packs=(),
    )
    assert decode_voltages(packet) == expected
    assert decode_voltages(bytes.fromhex("a10131")) == ElectricalReadings()
    assert decode_voltages(bytes.fromhex("a10131a20107")) == ElectricalReadings()

    pack = bytes.fromhex("a31506") + b"TESTPACK00000001" + bytes.fromhex("80110300")
    decoded = decode_voltages(packet + pack)
    assert decoded.packs == (
        PackElectrical(serial="TESTPACK00000001", voltage_v=448.0, current_raw_a=0.03),
    )

    bad_pack_len = bytes.fromhex("a30506") + b"1234"
    bad_pack_serial = bytes.fromhex("a31506") + b"\xff" * 16 + bytes.fromhex("80110300")
    bad_pack_neg_v = bytes.fromhex("a31506") + b"TESTPACK00000002" + bytes.fromhex("ffff0300")
    for invalid in (
        b"",
        packet[:-1],
        packet + record,
        packet + b"\xa3",
        packet[:22] + b"\xff\xff" + packet[24:],
        packet + pack + pack,
        packet + bad_pack_len,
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
    with pytest.raises(ProtocolError):
        decode_scan_page(
            b"\x00"
            + tlv(0xA1, b"X")
            + tlv(0xA2, b"\x01\x02")
            + tlv(0xA3, b"\x01")
            + tlv(0xA4, b"\x01")
        )

    assert decode_network_report(tlv(0xA1, b"\x01") + tlv(0xA3, b"\x00")) == {
        "wifi_connected": True,
        "cloud_connected": False,
    }
    assert decode_network_report(tlv(0xA1, b"\x02")) == {}
