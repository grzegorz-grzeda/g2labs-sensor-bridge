---
id: ISSUE-0002
title: Python scanner app
spec: SPEC-0001
status: done
---

# ISSUE-0002: Python scanner app

`sensor-bridge scanner -c scanner.toml`: BLE (bleak, filtered, repeat-suppressed), rtl_433 (raw JSON
forwarding), system telemetry (as `reading`). LWT/status + info per the contract.

Done when:
- BLE advert encoding, filter and repeat suppression are unit-tested;
- system telemetry produces the same `host_<hostname>` reading as v0.5.0;
- each source runs under a supervisor that restarts it with backoff after an exception (tested);
- MQTT password from `password_file` / `SENSOR_BRIDGE_MQTT_PASSWORD` works.
