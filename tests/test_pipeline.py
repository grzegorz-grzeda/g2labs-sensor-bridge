import json
import struct
from pathlib import Path

import pytest

from sensor_bridge import __version__
from sensor_bridge.aggregator.pipeline import Pipeline

GOLDEN = json.loads((Path(__file__).parent / "golden" / "discovery_v0.5.0.json").read_text())
ATC = bytes.fromhex("A4C138123456") + struct.pack(">hBBHB", 234, 45, 87, 2950, 7)


def atc(cnt=7):
    return bytes.fromhex("A4C138123456") + struct.pack(">hBBHB", 234, 45, 87, 2950, cnt)


def adv(payload=ATC, rssi=-70, mac="A4:C1:38:12:34:56"):
    return {"mac": mac, "rssi": rssi, "service_data": {"181a": payload.hex()}}


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def pipe(**over):
    cfg = {
        "devices": {"min_interval": 30, "only_named": ["rtl433"],
                    "names": {"A4:C1:38:12:34:56": "Salon", "Bresser-6in1/*/0": "Stacja"}},
        "rtl433": {"state_file": ""},
        "receivers": {"rssi_smoothing": 1.0},
    }
    for k, v in over.items():
        cfg.setdefault(k, {}).update(v)
    clk = Clock()
    p = Pipeline(cfg, clock=clk, wall=lambda: 1793660520.0 + clk.t)
    return p, clk


def send(p, scanner, kind, obj):
    return p.handle(f"sensor-bridge/raw/{scanner}/{kind}", json.dumps(obj).encode())


def by_topic(msgs):
    return {m.topic: (json.loads(m.payload) if m.payload and m.payload[0] in "{[" else m.payload) for m in msgs}


def states(msgs):
    return [json.loads(m.payload) for m in msgs if m.topic.endswith("/state")]


def test_discovery_matches_v0_5_0_golden():
    p, clk = pipe()
    out = []
    out += send(p, "g2labs_rpi", "ble", adv())
    out += send(p, "g2labs_rpi", "rtl433", {"model": "Bresser-6in1", "id": 5, "channel": 0,
                                            "temperature_C": 7.1, "wind_dir_deg": 10})
    out += send(p, "g2labs_rpi", "reading", {
        "device_id": "host_g2labs_rpi", "values": {"cpu_usage": 1.0, "memory_used": 512},
        "model": "Host", "manufacturer": "g2labs-sensor-bridge", "name": "g2labs-rpi", "aliases": ["g2labs-rpi"]})
    got = by_topic(out)
    for topic, expected in GOLDEN.items():
        assert topic in got, topic
        if "binary_sensor" in topic:      # sw version now comes from the scanner's info message
            for d, k in ((expected["device"], "sw_version"), (expected["origin"], "sw")):
                d.pop(k)
        assert got[topic] == expected, topic
    assert all(m.retain for m in out if m.topic.startswith("homeassistant/"))


def test_state_payload_receiver_rssi_ts():
    p, clk = pipe()
    out = send(p, "g2labs_rpi", "ble", adv(rssi=-71))
    [st] = states(out)
    assert st == {"temperature": 23.4, "humidity": 45.0, "battery": 87, "voltage": 2.95, "rssi": -71,
                  "receiver": "g2labs_rpi", "ts": 1793660520.0 + 1000.0}
    [m] = [m for m in out if m.topic == "sensor-bridge/atc_a4c138123456/state"]
    assert m.retain


def test_same_frame_from_second_scanner_is_deduplicated():
    p, clk = pipe()
    assert states(send(p, "g2labs_rpi", "ble", adv(rssi=-70)))
    clk.t += 1
    assert states(send(p, "rpi_04", "ble", adv(rssi=-90))) == []


def test_receiver_switches_to_clearly_stronger_scanner_and_values_come_from_any():
    p, clk = pipe()
    send(p, "g2labs_rpi", "ble", adv(atc(1), rssi=-80))
    clk.t += 31
    [st] = states(send(p, "rpi_04", "ble", adv(atc(2), rssi=-60)))   # new frame first heard by rpi_04
    assert st["receiver"] == "rpi_04" and st["rssi"] == -60
    clk.t += 31
    [st] = states(send(p, "g2labs_rpi", "ble", adv(atc(3), rssi=-78)))
    assert st["receiver"] == "rpi_04" and st["rssi"] == -60          # receiver's rssi, not the sender's


def test_throttle_min_interval():
    p, clk = pipe()
    assert states(send(p, "a", "ble", adv(atc(1))))
    clk.t += 10
    assert states(send(p, "a", "ble", adv(atc(2)))) == []
    clk.t += 25
    assert states(send(p, "a", "ble", adv(atc(3))))


def test_batched_adverts():
    p, clk = pipe(devices={"min_interval": 0})
    out = send(p, "a", "ble", [adv(atc(1)), adv(atc(2), mac="A4:C1:38:00:00:09")])
    assert len(states(out)) == 2


def test_only_named_rtl433_drops_neighbours():
    p, clk = pipe()
    assert states(send(p, "a", "rtl433", {"model": "Nexus-TH", "id": 9, "channel": 1, "temperature_C": 3}))  == []


def test_first_sight_of_scanner_announces_its_connectivity_once():
    p, clk = pipe()
    out = p.handle("sensor-bridge/bridge/rpi_04/status", b"online")
    assert "homeassistant/binary_sensor/sensor_bridge_rpi_04/connectivity/config" in by_topic(out)
    assert p.handle("sensor-bridge/bridge/rpi_04/status", b"offline") == []
    out = p.handle("sensor-bridge/bridge/rpi_04/info", json.dumps({"version": "1.0.0"}).encode())
    conf = by_topic(out)["homeassistant/binary_sensor/sensor_bridge_rpi_04/connectivity/config"]
    assert conf["device"]["sw_version"] == "1.0.0"
    assert conf["state_topic"] == "sensor-bridge/bridge/rpi_04/status"


@pytest.mark.parametrize("topic,payload", [
    ("sensor-bridge/raw/a/ble", b"garbage"),
    ("sensor-bridge/raw/a/ble", b'{"mac":"x"}'),
    ("sensor-bridge/raw/a/ble", b'[1, 2]'),
    ("sensor-bridge/raw/a/rtl433", b'{"model":"X","id":1,"temperature_C":"warm"}'),
    ("sensor-bridge/raw/a/reading", b'{"device_id":"h","values":{"bogus":1}}'),
    ("sensor-bridge/raw/a/unknown_kind", b'{}'),
    ("sensor-bridge/raw/Bad-Name/ble", json.dumps(adv()).encode()),
    ("sensor-bridge/raw/aggregator/ble", json.dumps(adv()).encode()),
    ("sensor-bridge/bridge/a/info", b"not json"),
    ("sensor-bridge/atc_a4c138123456/state", b"{}"),
])
def test_invalid_input_is_dropped(topic, payload):
    p, clk = pipe()
    assert states(p.handle(topic, payload)) == []


def test_unknown_ble_advert_ignored():
    p, clk = pipe()
    assert states(send(p, "a", "ble", {"mac": "00:11:22:33:44:55", "rssi": -50, "service_data": {"fcd2": "00"}})) == []


def test_on_connect_and_ha_restart_reannounce():
    p, clk = pipe(devices={"min_interval": 0})
    got = by_topic(p.on_connect())
    assert got["sensor-bridge/aggregator/status"] == "online"
    agg = got["homeassistant/binary_sensor/sensor_bridge_aggregator/connectivity/config"]
    assert agg["device"]["sw_version"] == __version__

    send(p, "a", "ble", adv(atc(1)))
    assert not any("/config" in m.topic for m in send(p, "a", "ble", adv(atc(2))))
    out = by_topic(p.handle("homeassistant/status", b"online"))
    assert "homeassistant/binary_sensor/sensor_bridge_a/connectivity/config" in out
    assert "homeassistant/binary_sensor/sensor_bridge_aggregator/connectivity/config" in out
    out = by_topic(send(p, "a", "ble", adv(atc(3))))
    assert "homeassistant/sensor/atc_a4c138123456/temperature/config" in out
    assert p.handle("homeassistant/status", b"offline") == []
