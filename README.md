# g2labs-sensor-bridge

Collects readings from home sensors (BLE thermometers, 433/868 MHz stations via rtl_433, host telemetry)
from several receivers around the house and publishes them to **Home Assistant** via MQTT with
**MQTT Discovery**, so devices and entities show up in HA automatically.

```
 scanners (thin, many)                    MQTT                 aggregator (one, next to HA)
┌───────────────────────────┐  <base>/raw/<scanner>/ble     ┌──────────────────────────────────┐
│ Pi / PC: sensor-bridge    │ ───────────────────────────▶ │ decode (BLE decoders, rtl_433)    │
│   scanner  (ble, rtl433,  │  <base>/raw/<scanner>/rtl433  │ receiver selection (smoothed RSSI)│──▶ HA discovery
│   system)                 │  <base>/raw/<scanner>/reading │ de-dup / throttle / only_named    │    + state
│ ESP32 (same contract)     │  <base>/bridge/<scanner>/...  │                                    │
└───────────────────────────┘                              └──────────────────────────────────┘
```

- **Scanners** only listen and forward raw frames — no decoding, no HA, no talking to each other — so an
  ESP32 can be one. The wire format is in [docs/mqtt-contract.md](docs/mqtt-contract.md).
- The **aggregator** is the only component that creates HA devices and entities.
- Design and decisions: [SPEC-0001](docs/specs/SPEC-0001-central-aggregator.md). Migration from v0.x:
  [docs/migration-1.0.md](docs/migration-1.0.md).

## Supported devices

| Raw kind | Device | Status |
|---|---|---|
| `ble` / decoder `atc` | Xiaomi LYWSD03MMC with **ATC1441** or **pvvx (custom)** firmware | ✅ |
| `reading` from the scanner's `[system]` | the scanner's host: CPU temperature, CPU usage, memory, disk usage | ✅ |
| `rtl433` | anything [rtl_433](https://github.com/merbanan/rtl_433) decodes that reports temperature / humidity / pressure / wind (speed, gust, direction) / rain / UV, e.g. Bresser 6-in-1 (= Sencor SWS 9300, 868.3 MHz) | 🧪 experimental |

Many cheap 433 MHz transmitters pick a new random id on every battery change. Name them as
`"Model/*/channel"` in the aggregator's `[devices.names]` and it pairs with the first id heard on that
channel, then follows the new id after the old one has been silent for `relearn_after` seconds. The HA
entity stays the same. Bindings live in `/var/lib/sensor-bridge/rtl433_bindings.json` on the aggregator.

BLE is passive (advertisements only, no pairing, no GATT connections), so sensor batteries are unaffected.

Every device gets entities for the metrics it reports, plus diagnostic ones (battery, voltage, RSSI,
which receiver currently serves it). Every scanner appears as a *Sensor bridge &lt;scanner&gt;* device with a
connectivity entity; the aggregator as *Sensor bridge aggregator*.

## Several receivers

Run a scanner on every machine with a radio. All forward what they hear; the aggregator de-duplicates
(same frame heard by several scanners is published once) and picks a **receiver** per device: the current
one stays until it has not heard the device for `takeover_after` s, or another scanner hears it
`rssi_hysteresis` dB stronger (RSSI smoothed per scanner, `rssi_smoothing`). Scanner names must be unique
and stable (default: hostname, `-` → `_`).

## Install

### Aggregator (Docker, next to Home Assistant)

Use [`docker-compose.example.yml`](docker-compose.example.yml) (aggregator + the Pi's own scanner):

```bash
mkdir -p sensor-bridge/state
base=https://raw.githubusercontent.com/grzegorz-grzeda/g2labs-sensor-bridge/main
curl -fsSL $base/aggregator.example.toml -o sensor-bridge/aggregator.toml
curl -fsSL $base/scanner.example.toml -o sensor-bridge/scanner.toml
nano sensor-bridge/aggregator.toml sensor-bridge/scanner.toml   # host = "mosquitto", credentials, names
docker compose up -d --build sensor-bridge-aggregator sensor-bridge
docker logs -f sensor-bridge-aggregator
```

### Scanner (Linux, systemd)

```bash
sudo useradd -r -s /usr/sbin/nologin sensor-bridge
sudo python3 -m venv /opt/sensor-bridge/venv
sudo /opt/sensor-bridge/venv/bin/pip install "g2labs-sensor-bridge[ble,system] @ git+https://github.com/grzegorz-grzeda/g2labs-sensor-bridge@v1.0.0"

sudo install -d /etc/sensor-bridge
sudo install -m 640 -g sensor-bridge scanner.example.toml /etc/sensor-bridge/scanner.toml
sudoedit /etc/sensor-bridge/scanner.toml

sudo -u sensor-bridge /opt/sensor-bridge/venv/bin/sensor-bridge scanner -c /etc/sensor-bridge/scanner.toml -v

sudo cp systemd/sensor-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now sensor-bridge
journalctl -u sensor-bridge -f
```

### Scanner (Docker, e.g. another Raspberry Pi)

See [`docker-compose.scanner.example.yml`](docker-compose.scanner.example.yml). BLE uses the host's BlueZ
(`/run/dbus` mounted read-only), so `bluetoothd` must run on the host. On Raspberry Pi OS Bluetooth may
start rfkill-soft-blocked: `rfkill unblock bluetooth`.

### Notes

- Python ≥ 3.11. Extras: `ble` (bleak), `system` (psutil). The aggregator needs neither.
- `rtl433`: install `rtl-433` (part of the Docker image), plug an RTL-SDR dongle, blacklist the DVB-T
  driver (`echo 'blacklist dvb_usb_rtl28xxu' | sudo tee /etc/modprobe.d/blacklist-rtl-sdr.conf`).
- MQTT password: `password`, `password_file`, or env `SENSOR_BRIDGE_MQTT_PASSWORD` (highest precedence).
- A scanner source that crashes (Bluetooth adapter gone, dongle unplugged) is restarted with backoff.
- On a Pi 4 the on-board Bluetooth shares the antenna with Wi-Fi; continuous scanning can degrade Wi-Fi.

## MQTT topics

| Topic | Who | Payload |
|---|---|---|
| `sensor-bridge/raw/<scanner>/{ble,rtl433,reading}` | scanner | raw frames, see [contract](docs/mqtt-contract.md) |
| `sensor-bridge/bridge/<scanner>/status` | scanner | `online` / `offline` (LWT, retained) |
| `sensor-bridge/bridge/<scanner>/info` | scanner | `{"version": "1.0.0", "kind": "python"}` (retained) |
| `sensor-bridge/aggregator/status` | aggregator | `online` / `offline` (LWT, retained) |
| `sensor-bridge/<device_id>/state` | aggregator | `{"temperature":23.4,"humidity":45,"battery":87,"voltage":2.95,"rssi":-71,"receiver":"g2labs_rpi","ts":1793660520.1}` |
| `homeassistant/sensor/<device_id>/<metric>/config` | aggregator | sensor discovery (retained) |
| `homeassistant/binary_sensor/sensor_bridge_<name>/connectivity/config` | aggregator | scanner / aggregator connectivity (retained) |

Discovery is re-sent when HA publishes `online` on `homeassistant/status`. Sensor entities become
*unavailable* via `expire_after` when no scanner hears them.

To remove a device from HA, clear its retained discovery topics:
`mosquitto_pub -r -n -t homeassistant/sensor/<device_id>/<metric>/config` for each metric.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[ble,system,dev]"
pytest
```

See [CLAUDE.md](CLAUDE.md) for architecture and how to add a decoder / raw kind / metric.

## License

MIT, see [LICENSE](LICENSE).
