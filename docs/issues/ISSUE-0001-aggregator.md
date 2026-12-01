---
id: ISSUE-0001
title: Aggregator service
spec: SPEC-0001
status: open
---

# ISSUE-0001: Aggregator service

`sensor-bridge aggregator -c aggregator.toml`: subscribes to the scanner topics of
[mqtt-contract.md](../mqtt-contract.md), decodes, selects receivers, de-duplicates, throttles, publishes HA
discovery + state.

Done when:
- pure pipeline (no MQTT) handles `ble`, `rtl433`, `reading`, scanner `status`/`info`, `homeassistant/status`;
- discovery equals `tests/golden/discovery_v0.5.0.json` (except sw version);
- receiver selection with EMA RSSI, `takeover_after`, `rssi_hysteresis` is tested;
- invalid messages are dropped without crashing;
- paho wiring with LWT `<base>/aggregator/status`.
