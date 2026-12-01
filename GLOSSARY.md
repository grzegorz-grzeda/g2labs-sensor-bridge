# Glossary

| Term | Meaning |
|---|---|
| **Scanner** | Thin receiver (Python app on a Pi/PC, or ESP32). Forwards raw radio frames and host telemetry to MQTT. Never talks to HA. |
| **Aggregator** | The one central service (rpi-01). Decodes, de-duplicates, selects receivers, publishes HA discovery and state. |
| **Raw frame** | Undecoded radio message as a scanner heard it: a BLE advert or an rtl_433 event. |
| **Reading** | One decoded sample of one device (`model.Reading`); also the contract kind for pre-decoded data. |
| **Device id** | Stable `[a-z0-9_]` id of a physical device, family-prefixed (`atc_`, `rtl433_`, `host_`). HA `unique_id` base. Never change for existing devices. |
| **Receiver** | The scanner currently selected to represent a device (shown in HA, `receiver` in state). |
| **Takeover** | Receiver change: current one silent for `takeover_after` s, or another hears the device `rssi_hysteresis` dB stronger (smoothed). |
| **Alias** | User-facing id accepted in `[devices.names]` (MAC, `model/id[/channel]`, hostname). |
| **Learn slot** | rtl_433 `[devices.names]` key `Model/*/channel` that follows id changes after battery swaps. |
| **Repeat suppression** | Scanner drops an advert identical to the last one forwarded for that MAC within `repeat_suppress` s. |
