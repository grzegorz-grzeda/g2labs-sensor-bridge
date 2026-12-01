"""The aggregator's brain: MQTT message in -> MQTT messages out. Pure (no client), single-threaded.

raw frame -> decode -> receiver selection -> only_named / de-dup / throttle -> HA discovery + state
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

from .. import contract
from ..decoders import BLE_DECODERS
from ..model import Reading
from ..rtl433 import FrameMerger, parse_event
from ..rtl433_learn import Learner
from .arbiter import Arbiter
from .ha import Discovery
from .router import Router

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Msg:
    topic: str
    payload: str | None
    qos: int = 1
    retain: bool = True


class Pipeline:
    def __init__(self, cfg: dict, clock=time.monotonic, wall=time.time):
        self.clock, self.wall = clock, wall
        mq, ha, dev = cfg.get("mqtt", {}), cfg.get("ha", {}), cfg.get("devices", {})
        rcv, ble, rtl = cfg.get("receivers", {}), cfg.get("ble", {}), cfg.get("rtl433", {})
        names = dev.get("names", {})

        self.topics = contract.Topics(mq.get("base_topic", "sensor-bridge"))
        self.ha_status = f"{ha.get('discovery_prefix', 'homeassistant')}/status"
        self.disc = Discovery(self.topics, ha.get("discovery_prefix", "homeassistant"),
                              int(ha.get("expire_after", 900)), names)
        self.arbiter = Arbiter(float(rcv.get("takeover_after", 300)), float(rcv.get("rssi_hysteresis", 6)),
                               float(rcv.get("rssi_smoothing", 0.3)))
        self.router = Router(float(dev.get("min_interval", 30)), set(dev.get("only_named", ["rtl433"])),
                             self.disc.is_named)
        self.decoders = [BLE_DECODERS[d] for d in ble.get("decoders", list(BLE_DECODERS))]
        self.learner = Learner(names, relearn_after=float(rtl.get("relearn_after", 300)),
                               state_file=rtl.get("state_file", "/var/lib/sensor-bridge/rtl433_bindings.json") or None,
                               clock=clock)
        self.merger = FrameMerger(float(rtl.get("merge_max_age", 900)), clock=clock)

        self.announced: set[tuple[str, str]] = set()   # (device_id, metric)
        self.scanners: dict[str, str | None] = {}      # scanner -> version (from info)
        self.announced_scanners: set[str] = set()
        self._warned: set[tuple[str, str]] = set()

    @property
    def subscriptions(self) -> list[str]:
        return [*self.topics.subscriptions, self.ha_status]

    # ------------------------------------------------------------------------------- lifecycle
    def on_connect(self) -> list[Msg]:
        """Broker (re)connected: retained state may be gone, announce everything again."""
        return [Msg(self.topics.aggregator_status, "online"), *self._reannounce()]

    def _reannounce(self) -> list[Msg]:
        self.announced.clear()  # sensors are re-announced with their next state
        self.announced_scanners.clear()
        topic, conf = self.disc.aggregator()
        out = [Msg(topic, json.dumps(conf))]
        for s in list(self.scanners):
            out += self._announce_scanner(s)
        return out

    def _announce_scanner(self, scanner: str) -> list[Msg]:
        self.announced_scanners.add(scanner)
        topic, conf = self.disc.receiver(scanner, self.scanners.get(scanner))
        return [Msg(topic, json.dumps(conf))]

    def _see_scanner(self, scanner: str) -> list[Msg]:
        if scanner not in self.scanners:
            log.info("New scanner '%s'", scanner)
            self.scanners[scanner] = None
        return [] if scanner in self.announced_scanners else self._announce_scanner(scanner)

    def _warn(self, scanner: str, kind: str, msg: str, *args) -> None:
        if (scanner, kind) in self._warned:
            log.debug(msg, *args)
        else:
            self._warned.add((scanner, kind))
            log.warning(msg + " (further ones logged at debug)", *args)

    # ------------------------------------------------------------------------------- input
    def handle(self, topic: str, payload: bytes) -> list[Msg]:
        if topic == self.ha_status:
            if payload == b"online":
                log.info("Home Assistant restarted - re-sending discovery")
                return self._reannounce()
            return []
        parsed = self.topics.parse(topic)
        if parsed is None:
            return []
        group, scanner, leaf = parsed
        if not contract.valid_scanner(scanner):
            self._warn(scanner, "name", "ignoring %s: invalid scanner name '%s'", topic, scanner)
            return []
        out = self._see_scanner(scanner)
        if group == "bridge":
            if leaf == "info":
                out += self._info(scanner, payload)
            return out
        if leaf not in contract.KINDS:
            self._warn(scanner, leaf, "ignoring %s: unknown kind '%s'", topic, leaf)
            return out
        try:
            objs = contract.items(payload)
        except ValueError as e:
            self._warn(scanner, leaf, "bad %s message from '%s': %s", leaf, scanner, e)
            return out
        now = self.clock()
        for obj in objs:
            try:
                decoded = self._decode(leaf, obj)
            except (ValueError, TypeError, KeyError) as e:
                self._warn(scanner, leaf, "bad %s item from '%s': %s", leaf, scanner, e)
                continue
            if decoded is not None:
                out += self._ingest(scanner, *decoded, now)
        return out

    def _info(self, scanner: str, payload: bytes) -> list[Msg]:
        try:
            info = json.loads(payload)
            version = info.get("version")
        except (ValueError, AttributeError):
            self._warn(scanner, "info", "bad info message from '%s'", scanner)
            return []
        version = version if isinstance(version, str) else None
        if self.scanners.get(scanner) == version:
            return []
        self.scanners[scanner] = version
        return self._announce_scanner(scanner)

    def _decode(self, kind: str, obj) -> tuple[Reading, float | None] | None:
        if kind == "ble":
            adv = contract.decode_advert(obj)
            for dec in self.decoders:
                r = dec(adv.mac, adv.service_data, adv.manufacturer_data)
                if r is not None:
                    return r, adv.rssi
            return None
        if kind == "rtl433":
            if not isinstance(obj, dict):
                raise ValueError("rtl433 event must be an object")
            r = parse_event(obj, self.learner or None)
            if r is None:
                return None
            rssi = r.values.get("rssi")
            return self.merger.merge(r), rssi
        r = contract.decode_reading(obj)
        return r, r.values.get("rssi")

    def _ingest(self, scanner: str, r: Reading, rssi: float | None, now: float) -> list[Msg]:
        receiver = self.arbiter.observe(r.device_id, scanner, rssi, now)
        if not self.router.accept(r, now):
            return []
        values = {k: v for k, v in r.values.items() if k != "rssi"}
        ema = self.arbiter.rssi(r.device_id, receiver)
        if ema is not None:
            values["rssi"] = round(ema, 1)
        r = Reading(source=r.source, device_id=r.device_id, values=values, model=r.model,
                    manufacturer=r.manufacturer, default_name=r.default_name, aliases=r.aliases,
                    connections=r.connections, counter=r.counter)
        out = []
        for key in (*values, "receiver"):
            if (r.device_id, key) not in self.announced:
                topic, conf = self.disc.sensor(r, key)
                out.append(Msg(topic, json.dumps(conf)))
                self.announced.add((r.device_id, key))
                log.info("Announced %s.%s ('%s')", r.device_id, key, self.disc.display_name(r))
        state = {**values, "receiver": receiver, "ts": round(self.wall(), 1)}
        out.append(Msg(self.disc.state_topic(r.device_id), json.dumps(state), qos=0, retain=True))
        log.debug("%s via %s (receiver %s): %s", r.device_id, scanner, receiver, values)
        return out
