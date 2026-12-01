import tomllib

from sensor_bridge.migrate import dumps, split_config

OLD = {
    "log_level": "INFO",
    "sources": [
        {"type": "ble", "decoders": ["atc"], "restart_scan_every": 600, "only_named": False, "adapter": "hci1"},
        {"type": "rtl433", "enabled": True, "command": ["rtl_433", "-F", "json"], "merge_max_age": 600,
         "only_named": True, "relearn_after": 120, "state_file": "/var/lib/sensor-bridge/b.json"},
        {"type": "system", "interval": 30, "hostname": "g2labs-rpi"},
    ],
    "sinks": [{"type": "mqtt_ha", "host": "mosquitto", "port": 1883, "username": "sensor-bridge",
               "password": "secret", "instance": "g2labs-rpi", "base_topic": "sensor-bridge",
               "discovery_prefix": "homeassistant", "expire_after": 900, "takeover_after": 200,
               "rssi_hysteresis": 8}],
    "devices": {"min_interval": 30, "names": {"A4:C1:38:00:00:01": "Salon", "Bresser-6in1/*/0": "Stacja"}},
}


def test_split_full_config():
    agg, scan = split_config(OLD)
    assert agg["mqtt"] == {"host": "mosquitto", "port": 1883, "username": "sensor-bridge", "password": "secret",
                           "base_topic": "sensor-bridge"}
    assert agg["ha"] == {"discovery_prefix": "homeassistant", "expire_after": 900}
    assert agg["receivers"] == {"takeover_after": 200, "rssi_hysteresis": 8}
    assert agg["ble"] == {"decoders": ["atc"]}
    assert agg["rtl433"] == {"merge_max_age": 600, "relearn_after": 120, "state_file": "/var/lib/sensor-bridge/b.json"}
    assert agg["devices"] == {"min_interval": 30, "only_named": ["rtl433"], "names": OLD["devices"]["names"]}

    assert scan["name"] == "g2labs_rpi"
    assert scan["mqtt"] == agg["mqtt"]
    assert scan["ble"] == {"enabled": True, "adapter": "hci1", "restart_scan_every": 600}
    assert scan["rtl433"] == {"enabled": True, "command": ["rtl_433", "-F", "json"]}
    assert scan["system"] == {"enabled": True, "interval": 30, "hostname": "g2labs-rpi"}


def test_absent_or_disabled_sources_are_disabled_in_scanner():
    old = {"sources": [{"type": "ble"}, {"type": "rtl433", "enabled": False}],
           "sinks": [{"type": "mqtt_ha", "host": "h"}]}
    agg, scan = split_config(old)
    assert "name" not in scan                 # hostname default, same as the old instance default
    assert scan["ble"] == {"enabled": True}
    assert scan["rtl433"] == {"enabled": False}
    assert scan["system"] == {"enabled": False}
    assert agg["devices"]["only_named"] == []


def test_dumps_roundtrip():
    agg, scan = split_config(OLD)
    assert tomllib.loads(dumps(agg)) == agg
    assert tomllib.loads(dumps(scan)) == scan
    assert tomllib.loads(dumps({"devices": {"names": {'we"ird\\key': "ąę"}}})) == {"devices": {"names": {'we"ird\\key': "ąę"}}}
