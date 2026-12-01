# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: SemVer.

## [1.0.0] - 2026-12-01

### Changed (BREAKING for deployments, not for Home Assistant)
- Split into **aggregator** (one, next to HA, sole publisher of HA discovery/state) and thin **scanners**
  that forward raw frames over MQTT (SPEC-0001, contract in `docs/mqtt-contract.md`).
- CLI: `sensor-bridge aggregator -c aggregator.toml` / `sensor-bridge scanner -c scanner.toml`.
- New config files replace `config.toml` (`[[sources]]`/`[[sinks]]` are gone).
- Receiver selection is central and uses smoothed RSSI; same `takeover_after` / `rssi_hysteresis`.

### Kept
- State/discovery topics, unique_ids, device ids, `receiver` field, bridge connectivity entities:
  HA keeps existing devices and history (golden test against v0.5.0).

### Added
- Scanner BLE filter (service-data UUIDs / company IDs) and repeat suppression.
- Source supervisor in the scanner: crashed sources restart with backoff.
- MQTT password from `password_file` or `SENSOR_BRIDGE_MQTT_PASSWORD`.
- Aggregator connectivity entity in HA.
- `sensor-bridge migrate-config`: splits a v0.x `config.toml` into the two new files (docs/migration-1.0.md).

### Removed
- All-in-one daemon mode and peer-to-peer arbitration over the state topic.

## [0.5.0] and earlier
- See git history: BLE ATC/pvvx, rtl_433 (merge, learn mode), system source, multi-receiver arbitration.
