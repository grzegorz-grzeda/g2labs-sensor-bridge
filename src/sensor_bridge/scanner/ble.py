"""Passive BLE scanner: forwards wanted adverts as raw frames (no decoding)."""
from __future__ import annotations

import asyncio
import logging
import time

from ..contract import BleAdvert, encode_advert, normalize_uuid
from .base import Publish, Source

log = logging.getLogger(__name__)

DEFAULT_SERVICE_UUIDS = ("181a", "fcd2")  # ATC1441/pvvx, BTHome


class AdvertFilter:
    """Keep only wanted service data / manufacturer data; drop repeats of an identical payload per MAC
    within `repeat_suppress` s (sensors repeat each measurement many times). Pure, clock injectable."""

    def __init__(self, service_uuids=DEFAULT_SERVICE_UUIDS, company_ids=(), repeat_suppress: float = 10,
                 clock=time.monotonic):
        self.uuids = {normalize_uuid(u) for u in service_uuids}
        self.company_ids = {int(c, 16) if isinstance(c, str) else int(c) for c in company_ids}
        self.repeat_suppress = repeat_suppress
        self.clock = clock
        self._last: dict[str, tuple[tuple, float]] = {}
        self._next_prune = 0.0

    def __call__(self, mac: str, rssi: float, service_data: dict, manufacturer_data: dict) -> BleAdvert | None:
        sd = {u.lower(): bytes(v) for u, v in service_data.items() if u.lower() in self.uuids}
        md = {c: bytes(v) for c, v in manufacturer_data.items() if c in self.company_ids}
        if not sd and not md:
            return None
        mac = mac.upper()
        if self.repeat_suppress > 0:
            now = self.clock()
            sig = (tuple(sorted(sd.items())), tuple(sorted(md.items())))
            prev = self._last.get(mac)
            if prev and prev[0] == sig and now - prev[1] < self.repeat_suppress:
                return None
            self._last[mac] = (sig, now)
            if now >= self._next_prune:
                self._last = {m: v for m, v in self._last.items() if now - v[1] < self.repeat_suppress}
                self._next_prune = now + self.repeat_suppress
        return BleAdvert(mac, rssi, sd, md)


class BleSource(Source):
    type = "ble"

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.adapter = cfg.get("adapter")
        self.restart_every = float(cfg.get("restart_scan_every", 600))
        self.filter = AdvertFilter(cfg.get("service_uuids", DEFAULT_SERVICE_UUIDS), cfg.get("company_ids", ()),
                                   float(cfg.get("repeat_suppress", 10)))

    async def run(self, publish: Publish, stop: asyncio.Event) -> None:
        from bleak import BleakScanner  # optional dependency, extra [ble]

        def on_adv(dev, adv):
            a = self.filter(dev.address, adv.rssi, adv.service_data, adv.manufacturer_data)
            if a is not None:
                publish("ble", encode_advert(a))

        kwargs = {"bluetooth_adapter": self.adapter} if self.adapter else {}
        scanner = BleakScanner(detection_callback=on_adv, **kwargs)
        log.info("[%s] scanning (service data %s, company ids %s)", self.name,
                 ", ".join(sorted(u[4:8] for u in self.filter.uuids)) or "-",
                 ", ".join(f"{c:04x}" for c in sorted(self.filter.company_ids)) or "-")
        while not stop.is_set():
            await scanner.start()  # raises if the adapter is missing/blocked -> supervisor restarts us
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.restart_every or None)
            except asyncio.TimeoutError:
                log.debug("[%s] periodic scanner restart", self.name)
            finally:
                await scanner.stop()
