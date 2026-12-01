---
title: Migration v0.x → v1.0 (aggregator + scanners)
spec: SPEC-0001
date: 2026-12-01
---

# Migration v0.x → v1.0

Goal: HA keeps every existing device, entity and its history. v1.0 publishes the same state topics,
discovery topics, unique_ids, device names and `receiver` values as v0.5.0, provided that:

- the aggregator's `[devices.names]` equals the old `[devices.names]` (names go into discovery);
- each scanner keeps its old instance name (`g2labs_rpi`, `g2labs_dell_precision_3650`, `rpi_04`);
- `base_topic` / `discovery_prefix` stay the same.

`sensor-bridge migrate-config -c config.toml -o <dir>` does this split for you: it writes `aggregator.toml`
and `scanner.toml` (mode 0600; they contain the MQTT password). Review them before use: the scanner's
`mqtt.host` must reach the broker from that machine; `devices.names` only matters on the aggregator.

## Order

1. **rpi-01, aggregator first.** In `~/homeassistant`:
   ```bash
   docker build -t g2labs-sensor-bridge:local https://github.com/grzegorz-grzeda/g2labs-sensor-bridge.git#v1.0.0
   docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/sensor-bridge:/cfg" g2labs-sensor-bridge:local \
     migrate-config -c /cfg/config.toml -o /cfg
   ```
   (the v0.x container keeps running meanwhile; `--user` makes the new 0600 files yours - if
   `config.toml` is root-only, run with `sudo` instead and `chown` the results). Add the `sensor-bridge-aggregator` service from
   `docker-compose.example.yml` (it mounts `./sensor-bridge/state` → `/var/lib/sensor-bridge`, so the rtl_433
   learned bindings carry over) and switch the existing `sensor-bridge` service to
   `command: ["scanner", "-c", "/config/scanner.toml"]`, keeping `hostname: g2labs-rpi`. Then
   `docker compose up -d --build sensor-bridge-aggregator sensor-bridge`.
2. **pc-01 (systemd).** `pip install` v1.0.0 into `/opt/sensor-bridge/venv`, run `migrate-config` on
   `/etc/sensor-bridge/config.toml`, install `scanner.toml` (drop `aggregator.toml`), update
   `ExecStart` to `sensor-bridge scanner -c /etc/sensor-bridge/scanner.toml` (see `systemd/`), restart.
3. **rpi-04 (Docker, pinned).** Bump the pinned ref to `v1.0.0` (or its commit), convert the config the same way,
   set `command: ["scanner", "-c", "/config/scanner.toml"]`, re-create.

Between steps 1 and 3 old v0.x instances and the aggregator both write state topics. Values are the same;
only `receiver` may alternate briefly. The v0.x instances ignore the raw topics.

## Check

- `mosquitto_sub -v -t 'sensor-bridge/bridge/+/status' -t sensor-bridge/aggregator/status` → all `online`.
- `mosquitto_sub -v -t 'sensor-bridge/raw/#'` → frames from every scanner.
- HA: *Settings → Devices*: no new thermometer/host devices, same names; one new device
  *Sensor bridge aggregator*. History graphs continue.
- Aggregator logs: `Announced …` lines with the familiar names, no `bad … message` warnings.

## Rollback

Re-deploy v0.5.0 (`#38635647ed709630b77a71deebc8db297e05c2d1`) with the old `config.toml` and stop the
aggregator. Topics and unique_ids are the same in both directions.
