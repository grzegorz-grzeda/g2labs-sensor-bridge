---
title: Scanner → aggregator MQTT contract
version: 1
spec: SPEC-0001
---

# Scanner → aggregator MQTT contract (v1)

How a **scanner** (Python app, ESP32, anything) hands frames to the **aggregator**. The aggregator alone
talks to Home Assistant. `<base>` is `sensor-bridge` unless configured otherwise.

## Scanner name

`<scanner>` matches `^[a-z0-9_]{1,64}$` and is unique per receiver and stable (it is shown in HA as the
device's `receiver` and names the receiver's connectivity entity). Convention: hostname, lowercased, every
run of other characters replaced by `_` (`rpi-04` → `rpi_04`). `aggregator` is reserved.

## Topics a scanner publishes

| Topic | QoS / retain | Payload |
|---|---|---|
| `<base>/bridge/<scanner>/status` | 1, retained | `online` on connect; `offline` as LWT and on clean shutdown |
| `<base>/bridge/<scanner>/info` | 1, retained, optional | `{"version": "1.0.0", "kind": "python"}` (free-form `kind`, e.g. `esp32`) |
| `<base>/raw/<scanner>/ble` | 0, not retained | one BLE advert object, or a JSON array of them (batching) |
| `<base>/raw/<scanner>/rtl433` | 0, not retained | one rtl_433 `-F json` event object, or an array |
| `<base>/raw/<scanner>/reading` | 0, not retained | one already-decoded reading object, or an array |

Payloads are UTF-8 JSON. Unknown fields are ignored (additive changes keep v1). A breaking change gets a
new kind name (e.g. `ble2`). Invalid messages are dropped and logged by the aggregator.

### `ble` advert

```json
{"mac": "A4:C1:38:12:34:56", "rssi": -71,
 "service_data": {"181a": "a4c13812345600ea2d570b8607"},
 "manufacturer_data": {"0499": "05..."}}
```

| Field | Required | Meaning |
|---|---|---|
| `mac` | yes | advertiser address, `XX:XX:XX:XX:XX:XX`, any case |
| `rssi` | yes | dBm, number |
| `service_data` | no | UUID → hex payload. UUID as 4 hex digits (16-bit) or full 128-bit form, any case |
| `manufacturer_data` | no | company ID as 4 hex digits (e.g. `0499`) → hex payload **without** the 2-byte company ID |

Hex strings: even length, no separators, any case. At least one of `service_data` / `manufacturer_data`.

**Scanner duties (keep it cheap):**

- Forward only adverts that carry a wanted service-data UUID or company ID (Python scanner defaults:
  service data `181a` (ATC1441/pvvx) and `fcd2` (BTHome)).
- Suppress repeats: do not forward an advert from a MAC whose kept payloads (all wanted service data +
  manufacturer data) are byte-identical to the last ones forwarded for that MAC within `repeat_suppress` s
  (default 10). Thermometers repeat each measurement many
  times; the aggregator needs it once per scanner.
- No decoding, no time stamps needed (the aggregator uses its own receive time).

### `rtl433` event

Exactly what `rtl_433 -C si -F json -M level` prints per line, e.g.
`{"time":"…","model":"Bresser-6in1","id":305441741,"channel":0,"temperature_C":7.1,"humidity":81,"rssi":-9.1}`.
`-M level` provides `rssi`, used for receiver selection.

### `reading` (pre-decoded, e.g. host telemetry)

```json
{"device_id": "host_g2labs_rpi",
 "values": {"cpu_usage": 12.3, "memory_usage": 41.6, "memory_used": 3072, "disk_usage": 63.2, "cpu_temperature": 51.2},
 "model": "Host", "manufacturer": "g2labs-sensor-bridge", "name": "g2labs-rpi", "aliases": ["g2labs-rpi"]}
```

| Field | Required | Meaning |
|---|---|---|
| `device_id` | yes | `^[a-z0-9_]+$`, stable; HA `unique_id` base. Family prefix (`host_`, …) |
| `values` | yes | metric key → number; keys from `METRICS` in `src/sensor_bridge/model.py` |
| `model`, `manufacturer`, `name` | no | HA device info; `name` is the default name (config `[devices.names]` wins) |
| `aliases` | no | extra ids usable as keys in `[devices.names]` |
| `counter` | no | frame counter for de-duplication |

A `reading` is published as is (throttled); `rssi` in `values` is optional.

## What the aggregator publishes (for reference, unchanged from v0.5.0)

| Topic | Payload |
|---|---|
| `<base>/<device_id>/state` | retained JSON: metrics + `receiver` (scanner name) + `ts` (unix s) |
| `homeassistant/sensor/<device_id>/<metric>/config` | sensor discovery, retained |
| `homeassistant/binary_sensor/sensor_bridge_<scanner>/connectivity/config` | receiver connectivity, retained |
| `<base>/aggregator/status` | `online`/`offline` (LWT) of the aggregator, retained |

## Processing in the aggregator

1. Decode (BLE decoders / rtl_433 mapping + learn mode + frame merge / reading validation).
2. Receiver selection per device: EMA of RSSI per (device, scanner); the current receiver stays until it has
   been silent for `takeover_after` s or another scanner's EMA is ≥ `rssi_hysteresis` dB better.
3. `only_named` filter, de-duplication by frame counter, `min_interval` throttle per device.
4. Discovery on first sight of each (device, metric); state with `receiver` = selected receiver.
