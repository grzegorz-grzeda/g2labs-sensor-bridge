import pytest

from sensor_bridge import contract as c
from sensor_bridge.decoders.atc import UUID_181A
from sensor_bridge.model import Reading


def test_scanner_name_slug_and_validation():
    assert c.scanner_name("rpi-04") == "rpi_04"
    assert c.scanner_name("G2Labs-Dell-Precision-3650") == "g2labs_dell_precision_3650"
    assert c.valid_scanner("g2labs_rpi")
    assert not c.valid_scanner("aggregator")       # reserved
    assert not c.valid_scanner("Bad-Name")
    assert not c.valid_scanner("")


def test_topics():
    t = c.Topics("sensor-bridge")
    assert t.status("rpi_04") == "sensor-bridge/bridge/rpi_04/status"
    assert t.info("rpi_04") == "sensor-bridge/bridge/rpi_04/info"
    assert t.raw("rpi_04", "ble") == "sensor-bridge/raw/rpi_04/ble"
    assert t.aggregator_status == "sensor-bridge/aggregator/status"
    assert t.parse("sensor-bridge/raw/rpi_04/ble") == ("raw", "rpi_04", "ble")
    assert t.parse("sensor-bridge/bridge/rpi_04/status") == ("bridge", "rpi_04", "status")
    assert t.parse("sensor-bridge/atc_x/state") is None
    assert t.parse("other/raw/a/ble") is None


def test_advert_roundtrip_short_uuid_and_company_id():
    adv = c.BleAdvert("a4:c1:38:12:34:56", -71, {UUID_181A: b"\x01\x02"}, {0x0499: b"\xff"})
    obj = c.encode_advert(adv)
    assert obj == {"mac": "A4:C1:38:12:34:56", "rssi": -71,
                   "service_data": {"181a": "0102"}, "manufacturer_data": {"0499": "ff"}}
    assert c.decode_advert(obj) == c.BleAdvert("A4:C1:38:12:34:56", -71, {UUID_181A: b"\x01\x02"}, {0x0499: b"\xff"})


def test_advert_accepts_128bit_uuid_any_case():
    adv = c.decode_advert({"mac": "A4:C1:38:12:34:56", "rssi": -60,
                           "service_data": {"0000181A-0000-1000-8000-00805F9B34FB": "AB"}})
    assert adv.service_data == {UUID_181A: b"\xab"}
    custom = "12345678-1234-1234-1234-1234567890ab"
    assert c.encode_advert(c.BleAdvert("00:00:00:00:00:01", -1, {custom: b"\x00"}, {}))["service_data"] == {custom: "00"}


@pytest.mark.parametrize("obj", [
    {},
    {"mac": "nope", "rssi": -1, "service_data": {"181a": "00"}},
    {"mac": "A4:C1:38:12:34:56", "rssi": "x", "service_data": {"181a": "00"}},
    {"mac": "A4:C1:38:12:34:56", "rssi": -1},
    {"mac": "A4:C1:38:12:34:56", "rssi": -1, "service_data": {"181a": "0"}},
    {"mac": "A4:C1:38:12:34:56", "rssi": -1, "service_data": {"18": "00"}},
    {"mac": "A4:C1:38:12:34:56", "rssi": -1, "manufacturer_data": {"zz": "00"}},
    {"mac": "A4:C1:38:12:34:56", "rssi": True, "service_data": {"181a": "00"}},
    [],
])
def test_invalid_adverts_raise_value_error(obj):
    with pytest.raises(ValueError):
        c.decode_advert(obj)


def test_reading_roundtrip():
    r = Reading(source="system", device_id="host_g2labs_rpi", values={"cpu_usage": 12.3},
                model="Host", manufacturer="g2labs-sensor-bridge", default_name="g2labs-rpi",
                aliases=("g2labs-rpi",))
    obj = c.encode_reading(r)
    assert obj == {"device_id": "host_g2labs_rpi", "values": {"cpu_usage": 12.3}, "model": "Host",
                   "manufacturer": "g2labs-sensor-bridge", "name": "g2labs-rpi", "aliases": ["g2labs-rpi"]}
    back = c.decode_reading(obj)
    assert (back.device_id, back.values, back.model, back.manufacturer, back.default_name, back.aliases) == \
        (r.device_id, r.values, r.model, r.manufacturer, r.default_name, r.aliases)
    assert back.source == "reading"


@pytest.mark.parametrize("obj", [
    {"device_id": "Host-X", "values": {"cpu_usage": 1}},
    {"device_id": "h", "values": {"bogus": 1}},
    {"device_id": "h", "values": {"cpu_usage": "1"}},
    {"device_id": "h", "values": {"cpu_usage": True}},
    {"device_id": "h", "values": {}},
    {"device_id": "h", "values": {"cpu_usage": 1}, "aliases": "x"},
    {"values": {"cpu_usage": 1}},
])
def test_invalid_readings_raise_value_error(obj):
    with pytest.raises(ValueError):
        c.decode_reading(obj)


def test_items_object_or_array():
    assert c.items(b'{"a":1}') == [{"a": 1}]
    assert c.items(b'[{"a":1},{"b":2}]') == [{"a": 1}, {"b": 2}]
    with pytest.raises(ValueError):
        c.items(b"not json")
    with pytest.raises(ValueError):
        c.items(b"42")
