"""Scanner process: runs the enabled sources under a supervisor and forwards their frames to MQTT."""
from __future__ import annotations

import asyncio
import json
import logging
import signal
import socket
import time

from .. import __version__, contract
from ..mqttconf import endpoint, make_client
from .base import Source, supervise

log = logging.getLogger(__name__)


def build_sources(cfg: dict) -> list[Source]:
    srcs: list[Source] = []
    if cfg.get("ble", {}).get("enabled", True):
        from .ble import BleSource
        srcs.append(BleSource(cfg.get("ble", {})))
    if cfg.get("rtl433", {}).get("enabled", False):
        from .rtl433 import Rtl433Source
        srcs.append(Rtl433Source(cfg.get("rtl433", {})))
    if cfg.get("system", {}).get("enabled", True):
        from .system import SystemSource
        srcs.append(SystemSource(cfg.get("system", {})))
    return srcs


class Uplink:
    """paho client (own network thread). `publish` is called from the asyncio loop and never blocks."""

    def __init__(self, cfg: dict, name: str):
        m = cfg.get("mqtt", {})
        self.name = name
        self.topics = contract.Topics(m.get("base_topic", "sensor-bridge"))
        self.host, self.port = endpoint(m)
        self.client = make_client(m, m.get("client_id", f"sensor-bridge-{name}"), self.topics.status(name))
        self.client.on_connect = self._on_connect
        self.client.on_connect_fail = lambda *_: log.warning(
            "MQTT broker %s:%s unreachable, retrying (up to every 60 s)", self.host, self.port)
        self.client.on_disconnect = self._on_disconnect
        self._dropped, self._last_warn = 0, float("-inf")

    def _on_connect(self, client, _ud, _flags, rc, _props=None):
        if getattr(rc, "is_failure", rc != 0):
            log.error("MQTT broker %s:%s refused connection: %s", self.host, self.port, rc)
            return
        log.info("MQTT connected to %s:%s as scanner '%s'", self.host, self.port, self.name)
        client.publish(self.topics.status(self.name), "online", qos=1, retain=True)
        client.publish(self.topics.info(self.name), json.dumps({"version": __version__, "kind": "python"}),
                       qos=1, retain=True)

    def _on_disconnect(self, _client, _ud, _flags, rc, _props=None):
        if getattr(rc, "is_failure", rc != 0):
            log.warning("MQTT disconnected: %s", rc)

    def start(self):
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()

    def stop(self):
        if self.client.is_connected():
            self.client.publish(self.topics.status(self.name), "offline", qos=1, retain=True).wait_for_publish(2)
        self.client.loop_stop()
        self.client.disconnect()

    def publish(self, kind: str, obj: dict) -> None:
        if not self.client.is_connected():
            self._dropped += 1
            now = time.monotonic()
            if now - self._last_warn >= 60:
                log.warning("MQTT not connected - dropped %d frame(s) so far", self._dropped)
                self._last_warn = now
            return
        self.client.publish(self.topics.raw(self.name, kind), json.dumps(obj, separators=(",", ":")), qos=0)


async def run(cfg: dict) -> None:
    name = cfg.get("name") or contract.scanner_name(socket.gethostname())
    if not contract.valid_scanner(name):
        raise SystemExit(f"invalid scanner name {name!r}: use [a-z0-9_], max 64, not 'aggregator'")
    srcs = build_sources(cfg)
    if not srcs:
        raise SystemExit("no source enabled ([ble], [rtl433], [system])")
    uplink = Uplink(cfg, name)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows
            pass

    uplink.start()
    try:
        tasks = [asyncio.create_task(supervise(s, uplink.publish, stop), name=s.name) for s in srcs]
        await stop.wait()
        await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        uplink.stop()
        log.info("stopped")
