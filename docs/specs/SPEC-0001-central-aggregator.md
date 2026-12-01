---
id: SPEC-0001
title: Central HA aggregator with thin scanners
status: accepted
date: 2026-12-01
version: 1.0.0
---

# SPEC-0001: Central HA aggregator with thin scanners

## Problem

Up to v0.5.0 every bridge instance decodes frames, talks to Home Assistant, and coordinates with the other
instances over the shared `<base>/<device_id>/state` topic to decide who publishes a sensor. That makes
every receiver heavy: an ESP32 could not join without re-implementing decoding, HA discovery and the
arbitration protocol.

## Decision

Split the daemon into two roles in one Python package (`sensor-bridge <role>`):

- **Scanner** (`sensor-bridge scanner`): thin. Listens to radios and forwards *raw* frames to MQTT on its
  own topics. No decoding, no HA, no talking to other scanners. Can also send ready-made host telemetry.
  The Python scanner runs on RPis and PCs; an ESP32 can implement the same contract.
- **Aggregator** (`sensor-bridge aggregator`): one instance, in Docker on rpi-01 next to HA. Decodes raw
  frames, de-duplicates frames heard by several scanners, picks the receiver for each device, throttles,
  and publishes HA discovery and state. It is the only component that creates HA devices and entities.

The wire contract between them is in [mqtt-contract.md](../mqtt-contract.md).

### Decisions taken in the grilling (2026-12-01)

| Question | Decision |
|---|---|
| What does a scanner send from BLE? | Only adverts carrying a configured service-data UUID or company ID (default `181a` = ATC/pvvx, `fcd2` = BTHome). Identical payload from the same MAC is suppressed for `repeat_suppress` s (default 10). |
| Where is rtl_433 decoded? | In the aggregator. The scanner forwards each rtl_433 JSON event as is; field mapping, learn mode (bindings file on rpi-01) and frame merging run centrally. |
| Old all-in-one mode? | Removed. All instances move to scanner mode at the cutover. |
| ESP32 firmware? | Out of scope; only the contract plus example payloads and tests. |

## HA compatibility (hard requirement)

After the migration HA must keep the existing devices, entities and their history. The aggregator
therefore publishes byte-for-byte the same as v0.5.0 for:

- state topic `sensor-bridge/<device_id>/state`, retained, JSON with the metric keys + `receiver` + `ts`;
- sensor discovery `homeassistant/sensor/<device_id>/<metric>/config` (same `unique_id`
  `<device_id>_<metric>`, same `device.identifiers`, name, model, manufacturer, connections);
- the `receiver` diagnostic entity;
- device_id schemes `atc_<mac>`, `rtl433_<model>_<id>[_ch<ch>]`, learn slots `rtl433_<model>_ch<ch>`,
  `host_<hostname>`;
- bridge connectivity entity per receiver: `homeassistant/binary_sensor/sensor_bridge_<scanner>/connectivity/config`
  on `sensor-bridge/bridge/<scanner>/status` (`online`/`offline`). The scanner keeps its old instance name
  (hostname slug), so `receiver` values and connectivity entities stay the same.

`tests/golden/discovery_v0.5.0.json` holds the discovery payloads produced by v0.5.0; a test asserts the
aggregator produces the same (except `sw_version`, which now comes from the scanner's `info`).

The only new HA device is *Sensor bridge aggregator* (connectivity of the aggregator itself).

### Changed semantics (not breaking for HA)

- **Receiver selection** is central. Same knobs, same meaning: the current receiver keeps a device until it
  has not reported it for `takeover_after` s, or another scanner hears it `rssi_hysteresis` dB stronger.
  RSSI is now an exponential moving average per (device, scanner) (`rssi_smoothing`, default 0.3) instead
  of a single sample, and silence is measured on the aggregator's monotonic clock (no clock-skew issue).
- **Values** are accepted from whichever scanner delivers a new frame first; `receiver` and `rssi` in the
  state are the selected receiver's name and smoothed RSSI.
- `ts` is the aggregator's wall clock at publish.

## Removed

- `sources/`, `sinks/`, `core.py` (all-in-one daemon) and the peer-to-peer arbitration over the state topic.
- Config format v0.x (`[[sources]]`, `[[sinks]]`). New files: `aggregator.toml`, `scanner.toml`.

## Robustness

- Scanner sources run under a supervisor: an exception restarts that source with backoff (1 s → 60 s)
  instead of silently ending it.
- MQTT password may come from `password_file` or env `SENSOR_BRIDGE_MQTT_PASSWORD` (for Docker secrets).

## Migration (cutover)

1. Deploy the aggregator on rpi-01 (reuses `./sensor-bridge/state` for rtl_433 bindings).
2. Switch each instance (rpi-01, pc-01, rpi-04) to `sensor-bridge scanner` with a `scanner.toml`; keep its
   name equal to the old instance name. Until all three are switched, old instances and the aggregator both
   write state topics; values are the same, so HA is unaffected, only `receiver` may flip for a minute.
3. Check in HA that no new sensor devices appeared and history continues.

## Out of scope / follow-ups

- ESP32 firmware implementing the scanner contract.
- Central scan-filter distribution over MQTT, BTHome decoder, per-scanner Mosquitto ACLs, CI, published image.
