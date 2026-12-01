"""only_named filter, de-duplication by frame counter and min_interval throttle, per device."""
from __future__ import annotations

from typing import Callable

from ..model import Reading


class Router:
    def __init__(self, min_interval: float = 30, only_named: set[str] | frozenset[str] = frozenset(),
                 is_named: Callable[[Reading], bool] = lambda r: True):
        self.min_interval = min_interval
        self.only_named = set(only_named)  # source kinds ("ble", "rtl433", "reading") that need a name
        self.is_named = is_named
        self.last: dict[str, tuple[float, int | None]] = {}

    def accept(self, r: Reading, now: float) -> bool:
        if r.source in self.only_named and not self.is_named(r):
            return False
        prev = self.last.get(r.device_id)
        if prev:
            if r.counter is not None and prev[1] == r.counter:
                return False  # same frame, e.g. heard by another scanner
            if now - prev[0] < self.min_interval:
                return False
        self.last[r.device_id] = (now, r.counter)
        return True
