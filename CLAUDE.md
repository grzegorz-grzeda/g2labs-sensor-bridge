# CLAUDE.md

Home sensors (BLE, SDR, host telemetry) → Home Assistant over MQTT discovery.
Two roles in one package (SPEC-0001): thin **scanners** forward raw frames over MQTT; one central
**aggregator** (Docker on rpi-01 next to HA + Mosquitto) decodes and publishes HA discovery + state.
Wire contract: `docs/mqtt-contract.md` (ESP32 scanners implement it too).

## Architecture (`src/sensor_bridge/`)

- `model.py` – `Reading` (one sample from one device) and the `METRICS` catalogue (key → HA device_class/unit/...).
  `Reading` rejects keys not in `METRICS`.
- `contract.py` – topics (`Topics`) and payload codecs (`BleAdvert`, `encode/decode_advert`, `encode/decode_reading`,
  `items` for object-or-array). Pure; shared by both roles. Raw kinds: `ble`, `rtl433`, `reading`.
- `decoders/` – BLE decoders `decode(address, service_data, manufacturer_data) -> Reading | None`, pure,
  registered in `decoders/__init__.py:BLE_DECODERS`. Run in the aggregator only.
- `rtl433.py` (`FIELD_MAP`, `parse_event`, `FrameMerger`) + `rtl433_learn.py` (learn slots `"Model/*/ch"`,
  bindings file) – aggregator side.
- `aggregator/` – `pipeline.py` (`Pipeline.handle(topic, payload) -> [Msg]`, pure, single-threaded),
  `arbiter.py` (receiver selection: EMA RSSI, `takeover_after`, `rssi_hysteresis`), `router.py`
  (only_named, de-dup by frame counter, `min_interval`), `ha.py` (discovery payloads), `service.py` (paho).
- `scanner/` – `base.py` (`Source.run(publish, stop)` + `supervise` = restart with backoff on exception),
  `ble.py` (bleak + `AdvertFilter`: wanted UUIDs/company ids, repeat suppression), `rtl433.py` (subprocess,
  forwards JSON events), `system.py` (psutil → `reading`), `service.py` (paho uplink, LWT, info).
- `__main__.py` – `sensor-bridge {aggregator,scanner} -c <toml>`.

## HA compatibility invariants (live deployment depends on them)

- State topic `<base>/<device_id>/state`, discovery `homeassistant/sensor/<device_id>/<metric>/config`, unique_ids
  `<device_id>_<metric>`, device identifiers, `receiver` entity and field, receiver connectivity entity
  `sensor_bridge_<scanner>` – all identical to v0.5.0. Guarded by `tests/golden/discovery_v0.5.0.json`
  (`test_pipeline.py`). **Never change these** or HA creates duplicate devices.
- `device_id`: stable, `[a-z0-9_]`, family prefix (`atc_<mac>`, `rtl433_<model>_<id>[_ch<ch>]`, learn slots
  `rtl433_<model>_ch<ch>`, `host_<hostname>`).
- Scanner name = old instance name (hostname slug); unique and stable; `aggregator` is reserved.
- Contract changes must be additive; breaking → new raw kind name. Update `docs/mqtt-contract.md`.

## Conventions

- New metric → `METRICS`. New BLE device → module in `decoders/` + register + tests with real captured payloads;
  scanners must forward its UUID/company id (`[ble] service_uuids` / `company_ids`). New radio → scanner
  `Source` + new raw kind in `contract.KINDS` + aggregator `_decode` branch.
- Configs: `aggregator.example.toml`, `scanner.example.toml`; keep in sync with code. Real configs hold the
  MQTT password – never commit or print them.
- Docs: specs `docs/specs/SPEC-NNNN-*.md`, issues `docs/issues/ISSUE-NNNN-*.md` (`done-` prefix when finished),
  `CHANGELOG.md`, `GLOSSARY.md`. Version lives only in `src/sensor_bridge/__init__.py` (SemVer, tag `vX.Y.Z`).

## Testing

`pip install -e ".[ble,system,dev]" && pytest`. Tests must not need a radio or a broker.
Manual end-to-end: `mosquitto -p 18830`, then `sensor-bridge aggregator -c agg.toml -v` and
`sensor-bridge scanner -c scan.toml -v` pointing at it, and `mosquitto_sub -p 18830 -v -t '#'`.

## Deployments (see home-network repo `docs/services/sensor-bridge.md`)

rpi-01: Docker, aggregator + scanner `g2labs_rpi`, builds from git. pc-01: systemd scanner
`g2labs_dell_precision_3650`. rpi-04: Docker scanner `rpi_04`, pinned. Don't redeploy without the owner's OK.

## Ideas / roadmap

- ESP32 scanner firmware (contract v1).
- BTHome v2 decoder (scanners already forward `fcd2`).
- `binary_sensor` support (rtl_433 `battery_ok`, contacts) – needs a component field in `Metric`.
- Scan filter distributed by the aggregator (retained topic), per-scanner Mosquitto ACLs.
- CI, multi-arch image on GHCR.
