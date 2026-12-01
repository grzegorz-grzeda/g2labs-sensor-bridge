import asyncio
import json
import sys

import pytest

from sensor_bridge.contract import BleAdvert
from sensor_bridge.mqttconf import mqtt_password
from sensor_bridge.scanner.base import Source, supervise
from sensor_bridge.scanner.ble import AdvertFilter
from sensor_bridge.scanner.rtl433 import Rtl433Source

U181A = "0000181a-0000-1000-8000-00805f9b34fb"
UFCD2 = "0000fcd2-0000-1000-8000-00805f9b34fb"
UFE95 = "0000fe95-0000-1000-8000-00805f9b34fb"
MAC = "A4:C1:38:12:34:56"


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def flt(**kw):
    clk = Clock()
    return AdvertFilter(clock=clk, **kw), clk


def test_filter_keeps_only_wanted_entries():
    f, _ = flt()
    a = f(MAC, -70, {U181A: b"\x01", UFE95: b"\x02"}, {0x004C: b"apple"})
    assert a == BleAdvert(MAC, -70, {U181A: b"\x01"}, {})
    assert f("11:22:33:44:55:66", -50, {UFE95: b"\x02"}, {0x004C: b"x"}) is None
    assert f(MAC.lower(), -1, {UFCD2: b"\x40"}, {}).mac == MAC             # BTHome by default


def test_filter_company_ids_and_short_uuid_config():
    f, _ = flt(service_uuids=["FE95"], company_ids=["0499"])
    assert f(MAC, -1, {U181A: b"\x01"}, {}) is None
    assert f(MAC, -1, {UFE95: b"\x01"}, {}).service_data == {UFE95: b"\x01"}
    assert f("00:00:00:00:00:02", -1, {}, {0x0499: b"\x05"}).manufacturer_data == {0x0499: b"\x05"}


def test_repeat_suppression_per_mac():
    f, clk = flt(repeat_suppress=10)
    assert f(MAC, -70, {U181A: b"\x01"}, {})
    clk.t = 5
    assert f(MAC, -60, {U181A: b"\x01"}, {}) is None                     # same payload, rssi irrelevant
    assert f("00:00:00:00:00:02", -60, {U181A: b"\x01"}, {})             # other device
    assert f(MAC, -60, {U181A: b"\x02"}, {})                             # payload changed
    clk.t = 6
    assert f(MAC, -60, {U181A: b"\x02"}, {}) is None
    clk.t = 16
    assert f(MAC, -60, {U181A: b"\x02"}, {})                             # window over


def test_repeat_suppression_off():
    f, _ = flt(repeat_suppress=0)
    assert f(MAC, -70, {U181A: b"\x01"}, {}) and f(MAC, -70, {U181A: b"\x01"}, {})


def test_suppression_table_is_pruned():
    f, clk = flt(repeat_suppress=10)
    for i in range(3000):
        f(f"00:00:00:00:{i >> 8:02X}:{i & 255:02X}", -1, {U181A: b"\x01"}, {})
    clk.t = 100
    f(MAC, -1, {U181A: b"\x01"}, {})
    assert len(f._last) < 100


class Crashy(Source):
    type = "crashy"

    def __init__(self, fails):
        super().__init__({})
        self.fails, self.runs = fails, 0

    async def run(self, publish, stop):
        self.runs += 1
        if self.runs <= self.fails:
            raise RuntimeError("adapter gone")
        publish("reading", {"ok": self.runs})
        stop.set()


def test_supervisor_restarts_crashed_source_with_backoff():
    src, got, sleeps = Crashy(fails=3), [], []

    async def main():
        stop = asyncio.Event()

        async def fake_wait(stop, timeout):
            sleeps.append(timeout)

        await supervise(src, lambda k, o: got.append(o), stop, wait=fake_wait)

    asyncio.run(main())
    assert src.runs == 4 and got == [{"ok": 4}]
    assert sleeps == [1, 2, 4]


def test_supervisor_stops_when_source_returns():
    class Done(Source):
        type = "done"

        async def run(self, publish, stop):
            return

    asyncio.run(supervise(Done({}), lambda k, o: None, asyncio.Event()))


def test_rtl433_forwards_raw_json_events():
    ev = {"model": "Bresser-6in1", "id": 1, "temperature_C": 7.1}
    script = f"print({json.dumps(json.dumps(ev))}); print('not json'); print('[1]'); print('{{\"time\": 1}}')"
    src = Rtl433Source({"command": [sys.executable, "-c", script]})
    got = []

    async def main():
        stop = asyncio.Event()

        def publish(kind, obj):
            got.append((kind, obj))
            stop.set()

        await asyncio.wait_for(src.run(publish, stop), 5)

    asyncio.run(main())
    assert got == [("rtl433", ev)]


def test_rtl433_missing_binary_disables_source():
    src = Rtl433Source({"command": ["/nonexistent/rtl_433"]})
    asyncio.run(asyncio.wait_for(src.run(lambda k, o: None, asyncio.Event()), 5))


def test_mqtt_password_sources(tmp_path, monkeypatch):
    monkeypatch.delenv("SENSOR_BRIDGE_MQTT_PASSWORD", raising=False)
    assert mqtt_password({"password": "inline"}) == "inline"
    pf = tmp_path / "pw"
    pf.write_text("from-file\n")
    assert mqtt_password({"password": "inline", "password_file": str(pf)}) == "from-file"
    monkeypatch.setenv("SENSOR_BRIDGE_MQTT_PASSWORD", "from-env")
    assert mqtt_password({"password_file": str(pf)}) == "from-env"
    assert mqtt_password({}) == "from-env"
    monkeypatch.delenv("SENSOR_BRIDGE_MQTT_PASSWORD")
    assert mqtt_password({}) is None
    with pytest.raises(SystemExit):
        mqtt_password({"password_file": str(tmp_path / "missing")})
