"""MQTT client setup shared by the aggregator and the scanner ([mqtt] config section)."""
from __future__ import annotations

import os

ENV_PASSWORD = "SENSOR_BRIDGE_MQTT_PASSWORD"


def mqtt_password(m: dict) -> str | None:
    """Precedence: env SENSOR_BRIDGE_MQTT_PASSWORD > password_file > password."""
    if os.environ.get(ENV_PASSWORD):
        return os.environ[ENV_PASSWORD]
    if m.get("password_file"):
        try:
            with open(m["password_file"]) as f:
                return f.read().strip()
        except OSError as e:
            raise SystemExit(f"cannot read MQTT password_file: {e}") from None
    return m.get("password")


def make_client(m: dict, client_id: str, will_topic: str):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    if m.get("username"):
        client.username_pw_set(m["username"], mqtt_password(m))
    if m.get("tls"):
        client.tls_set()
    client.will_set(will_topic, "offline", qos=1, retain=True)
    client.reconnect_delay_set(1, 60)
    return client


def endpoint(m: dict) -> tuple[str, int]:
    return m.get("host", "localhost"), int(m.get("port", 1883))
