"""Central receiver selection.

Several scanners may hear the same device. For each device the aggregator keeps one *receiver* (shown in HA
as `receiver`). The receiver stays until

  * it has not reported the device for `takeover_after` s (scanner down, device out of its range), or
  * another scanner hears the device at least `rssi_hysteresis` dB stronger.

RSSI is an exponential moving average per (device, scanner) with weight `smoothing` for the newest sample,
so one lucky advert does not flip the receiver. Times are the aggregator's monotonic clock.
Pure logic, no MQTT.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


class Arbiter:
    def __init__(self, takeover_after: float = 300, rssi_hysteresis: float = 6, smoothing: float = 0.3):
        if not 0 < smoothing <= 1:
            raise ValueError("rssi_smoothing must be in (0, 1]")
        self.takeover_after = takeover_after
        self.hysteresis = rssi_hysteresis
        self.alpha = smoothing
        self._ema: dict[tuple[str, str], float] = {}
        self._seen: dict[tuple[str, str], float] = {}
        self._receiver: dict[str, str] = {}

    def rssi(self, device_id: str, scanner: str) -> float | None:
        return self._ema.get((device_id, scanner))

    def receiver(self, device_id: str) -> str | None:
        return self._receiver.get(device_id)

    def observe(self, device_id: str, scanner: str, rssi: float | None, now: float) -> str:
        """Record that `scanner` heard `device_id`; return the device's receiver after this observation."""
        key = (device_id, scanner)
        if rssi is not None:
            prev = self._ema.get(key)
            self._ema[key] = rssi if prev is None else prev + self.alpha * (rssi - prev)
        self._seen[key] = now

        cur = self._receiver.get(device_id)
        if cur is None:
            self._receiver[device_id] = scanner
            return scanner
        if cur == scanner:
            return cur
        silent = now - self._seen.get((device_id, cur), float("-inf"))
        mine, theirs = self._ema.get(key), self._ema.get((device_id, cur))
        if silent >= self.takeover_after:
            reason = f"'{cur}' silent {silent:.0f} s"
        elif mine is not None and theirs is not None and mine >= theirs + self.hysteresis:
            reason = f"rssi {theirs:.0f} -> {mine:.0f}"
        else:
            return cur
        log.info("%s: receiver %s -> %s (%s)", device_id, cur, scanner, reason)
        self._receiver[device_id] = scanner
        return scanner
