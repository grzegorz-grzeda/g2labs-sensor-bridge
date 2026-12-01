"""Home Assistant MQTT discovery payloads.

The sensor and receiver-connectivity payloads must stay identical to v0.5.0 (unique_ids, device identifiers,
names, state topics), so HA keeps the existing devices and their history after the migration to the
aggregator. Guarded by tests/golden/discovery_v0.5.0.json.

  <base>/<device_id>/state                                        state JSON (+ receiver, ts), retained
  <disc>/sensor/<device_id>/<metric>/config                       sensor discovery, retained
  <disc>/binary_sensor/sensor_bridge_<scanner>/connectivity/config  receiver connectivity, retained
  <disc>/binary_sensor/sensor_bridge_aggregator/connectivity/config aggregator connectivity, retained
"""
from __future__ import annotations

from .. import __version__
from ..contract import Topics
from ..model import METRICS, Reading

ORIGIN = "g2labs-sensor-bridge"


class Discovery:
    def __init__(self, topics: Topics, discovery_prefix: str = "homeassistant", expire_after: int = 900,
                 names: dict[str, str] | None = None):
        self.topics = topics
        self.disc = discovery_prefix
        self.expire_after = expire_after
        # [devices.names] keys are device_ids or aliases; MAC aliases match case-insensitively
        self.names: dict[str, str] = {}
        for k, v in (names or {}).items():
            self.names[k] = v
            self.names[k.upper()] = v

    def is_named(self, r: Reading) -> bool:
        return any(k in self.names or k.upper() in self.names for k in (r.device_id, *r.aliases))

    def display_name(self, r: Reading) -> str:
        for key in (r.device_id, *r.aliases):
            if key in self.names:
                return self.names[key]
        return r.default_name or r.device_id

    def state_topic(self, device_id: str) -> str:
        return f"{self.topics.base}/{device_id}/state"

    def _device_block(self, r: Reading) -> dict:
        device = {
            "identifiers": [r.device_id],
            "name": self.display_name(r),
            "manufacturer": r.manufacturer or None,
            "model": r.model or None,
        }
        if r.connections:
            device["connections"] = [list(c) for c in r.connections]
        return {k: v for k, v in device.items() if v is not None}

    def sensor(self, r: Reading, key: str) -> tuple[str, dict]:
        if key == "receiver":
            conf = {
                "name": "Receiver",
                "unique_id": f"{r.device_id}_receiver",
                "state_topic": self.state_topic(r.device_id),
                "value_template": "{{ value_json.receiver }}",
                "entity_category": "diagnostic",
                "icon": "mdi:access-point",
            }
        else:
            m = METRICS[key]
            conf = {
                "name": m.name,
                "unique_id": f"{r.device_id}_{key}",
                "state_topic": self.state_topic(r.device_id),
                "value_template": f"{{{{ value_json.{key} }}}}",
                "device_class": m.device_class,
                "unit_of_measurement": m.unit,
                "state_class": m.state_class,
                "entity_category": m.entity_category,
                "suggested_display_precision": m.precision,
                "icon": m.icon,
            }
        conf.update({
            "expire_after": self.expire_after,
            "device": self._device_block(r),
            "origin": {"name": ORIGIN},
        })
        conf = {k: v for k, v in conf.items() if v is not None}
        return f"{self.disc}/sensor/{r.device_id}/{key}/config", conf

    def _connectivity(self, node: str, name: str, state_topic: str, version: str | None) -> tuple[str, dict]:
        device = {"identifiers": [node], "name": name, "manufacturer": "g2labs", "model": ORIGIN}
        origin = {"name": ORIGIN}
        if version:
            device["sw_version"] = version
            origin["sw"] = version
        conf = {
            "name": "Connectivity",
            "unique_id": f"{node}_connectivity",
            "state_topic": state_topic,
            "payload_on": "online",
            "payload_off": "offline",
            "device_class": "connectivity",
            "entity_category": "diagnostic",
            "device": device,
            "origin": origin,
        }
        return f"{self.disc}/binary_sensor/{node}/connectivity/config", conf

    def receiver(self, scanner: str, version: str | None = None) -> tuple[str, dict]:
        """Connectivity of one scanner (same entity the v0.5.0 bridge instance had)."""
        return self._connectivity(f"sensor_bridge_{scanner}", f"Sensor bridge {scanner}",
                                  self.topics.status(scanner), version)

    def aggregator(self) -> tuple[str, dict]:
        return self._connectivity("sensor_bridge_aggregator", "Sensor bridge aggregator",
                                  self.topics.aggregator_status, __version__)
