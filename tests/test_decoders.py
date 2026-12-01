import struct

import pytest

from sensor_bridge.aggregator.ha import Discovery
from sensor_bridge.aggregator.router import Router
from sensor_bridge.contract import Topics
from sensor_bridge.model import Reading
from sensor_bridge.decoders.atc import UUID_181A, decode, decode_181a
from sensor_bridge.rtl433 import parse_event

MAC = bytes.fromhex("A4C138123456")


def test_atc1441():
    r = decode_181a(MAC + struct.pack(">hBBHB", 234, 45, 87, 2950, 7))
    assert r.device_id == "atc_a4c138123456"
    assert r.aliases == ("A4:C1:38:12:34:56",)
    assert r.values == {"temperature": 23.4, "humidity": 45.0, "battery": 87, "voltage": 2.95}
    assert r.counter == 7
    assert "ATC1441" in r.model


def test_pvvx_negative_temperature():
    r = decode_181a(MAC[::-1] + struct.pack("<hHHBBB", -525, 6137, 3012, 99, 200, 0))
    assert r.device_id == "atc_a4c138123456"
    assert r.values["temperature"] == -5.25
    assert r.values["humidity"] == 61.37
    assert r.values["voltage"] == 3.012
    assert "pvvx" in r.model


def test_unknown_length_ignored():
    assert decode_181a(b"\x00" * 10) is None
    assert decode("x", {}, {}) is None
    assert decode("x", {UUID_181A: b"\x01\x02"}, {}) is None


def test_reading_rejects_unknown_metric():
    with pytest.raises(ValueError):
        Reading(source="t", device_id="d", values={"bogus": 1})


def test_rtl433_mapping():
    r = parse_event({"model": "Acurite-Tower", "id": 12345, "channel": "A",
                     "temperature_F": 68.0, "humidity": 40, "rssi": -7.1})
    assert r.device_id == "rtl433_acurite_tower_12345_cha"
    assert r.aliases == ("Acurite-Tower/12345/A",)
    assert r.values == {"temperature": 20.0, "humidity": 40.0, "rssi": -7.1}
    assert parse_event({"model": "X", "id": 1, "rssi": -3}) is None  # no real measurement
    assert parse_event({"time": "..."}) is None


def test_router_dedup_and_throttle():
    rt = Router(min_interval=30)
    mk = lambda cnt: Reading(source="ble", device_id="d", values={"temperature": 1.0}, counter=cnt)
    assert rt.accept(mk(1), now=0)
    assert not rt.accept(mk(1), now=100)  # same counter
    assert not rt.accept(mk(2), now=10)   # throttled
    assert rt.accept(mk(3), now=100)


def test_router_only_named_matches_mac_case_insensitive():
    d = Discovery(Topics(), names={"a4:c1:38:12:34:56": "Salon"})
    rt = Router(only_named={"ble"}, is_named=d.is_named)
    r = decode_181a(MAC + struct.pack(">hBBHB", 1, 1, 1, 1, 1))
    assert rt.accept(r, now=0)
    other = decode_181a(bytes(6) + struct.pack(">hBBHB", 1, 1, 1, 1, 1))
    assert not rt.accept(other, now=0)


def test_rtl433_wind_m_s_converted():
    r = parse_event({"model": "Nexus-TH", "id": 7, "temperature_C": 5.0, "wind_avg_m_s": 2.5})
    assert r.values["wind_speed"] == 9.0


def test_bresser_6in1_alternating_frames_are_merged():
    from sensor_bridge.rtl433 import FrameMerger
    t = [0.0]
    m = FrameMerger(max_age=900, clock=lambda: t[0])
    a = parse_event({"model": "Bresser-6in1", "id": 0x1234ABCD, "channel": 0, "temperature_C": 7.1,
                     "humidity": 81, "battery_ok": 1, "rssi": -9.0})
    b = parse_event({"model": "Bresser-6in1", "id": 0x1234ABCD, "channel": 0, "wind_max_m_s": 5.0,
                     "wind_avg_m_s": 2.5, "wind_dir_deg": 225, "rain_mm": 12.4, "uv": 1.5, "rssi": -10.0})
    assert a.device_id == b.device_id
    m.merge(a)
    t[0] = 12
    r = m.merge(b)
    assert r.values == {"temperature": 7.1, "humidity": 81.0, "rssi": -10.0, "wind_gust": 18.0,
                        "wind_speed": 9.0, "wind_direction": 225.0, "rain": 12.4, "uv_index": 1.5}
    t[0] = 1000                                   # temp/hum frames stopped arriving long ago
    r = m.merge(parse_event({"model": "Bresser-6in1", "id": 0x1234ABCD, "channel": 0, "wind_avg_m_s": 1.0}))
    assert "temperature" not in r.values and r.values["wind_speed"] == 3.6
