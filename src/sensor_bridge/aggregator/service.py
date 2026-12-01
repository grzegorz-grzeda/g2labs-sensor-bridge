"""Aggregator process: paho client around the pure Pipeline.

All pipeline calls happen on paho's network thread (on_connect / on_message), so the pipeline needs no
locks. The main thread only waits for SIGINT/SIGTERM.
"""
from __future__ import annotations

import logging
import signal
import threading

from ..mqttconf import endpoint, make_client
from .pipeline import Pipeline

log = logging.getLogger(__name__)


class Aggregator:
    def __init__(self, cfg: dict, pipeline: Pipeline | None = None):
        m = cfg.get("mqtt", {})
        self.pipeline = pipeline or Pipeline(cfg)
        self.host, self.port = endpoint(m)
        self.client = make_client(m, m.get("client_id", "sensor-bridge-aggregator"),
                                  self.pipeline.topics.aggregator_status)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_connect_fail = lambda *_: log.warning(
            "MQTT broker %s:%s unreachable, retrying (up to every 60 s)", self.host, self.port)
        self.client.on_disconnect = self._on_disconnect

    def _send(self, msgs) -> None:
        for m in msgs:
            self.client.publish(m.topic, m.payload, qos=m.qos, retain=m.retain)

    def _on_connect(self, client, _ud, _flags, rc, _props=None):
        if getattr(rc, "is_failure", rc != 0):
            log.error("MQTT broker %s:%s refused connection: %s", self.host, self.port, rc)
            return
        log.info("MQTT connected to %s:%s", self.host, self.port)
        try:
            self._send(self.pipeline.on_connect())
            for t in self.pipeline.subscriptions:
                client.subscribe(t)
        except Exception:
            log.exception("on_connect failed")

    def _on_disconnect(self, _client, _ud, _flags, rc, _props=None):
        if getattr(rc, "is_failure", rc != 0):
            log.warning("MQTT disconnected: %s", rc)

    def _on_message(self, _client, _ud, msg):
        try:  # an exception here would kill paho's network thread
            self._send(self.pipeline.handle(msg.topic, msg.payload))
        except Exception:
            log.exception("handling %s failed", msg.topic)

    def start(self):
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()

    def stop(self):
        if self.client.is_connected():
            self.client.publish(self.pipeline.topics.aggregator_status, "offline", qos=1,
                                retain=True).wait_for_publish(2)
        self.client.loop_stop()
        self.client.disconnect()


def run(cfg: dict) -> None:
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    agg = Aggregator(cfg)
    agg.start()
    try:
        stop.wait()
    finally:
        agg.stop()
        log.info("stopped")
