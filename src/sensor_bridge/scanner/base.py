"""Scanner sources and their supervisor.

A source hears frames and calls `publish(kind, obj)` with a contract payload object (see
docs/mqtt-contract.md). `run` returns when `stop` is set; returning earlier means "permanently done".
An exception is a failure: the supervisor logs it and restarts the source with exponential backoff, so a
BlueZ hiccup or an unplugged dongle never leaves the scanner silently running without that source.
"""
from __future__ import annotations

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from typing import Awaitable, Callable

log = logging.getLogger(__name__)

Publish = Callable[[str, dict], None]


class Source(ABC):
    type: str = ""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg.get("name", self.type)

    @abstractmethod
    async def run(self, publish: Publish, stop: asyncio.Event) -> None: ...


async def wait_or_stop(stop: asyncio.Event, timeout: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        pass


async def supervise(src: Source, publish: Publish, stop: asyncio.Event, min_backoff: float = 1,
                    max_backoff: float = 60,
                    wait: Callable[[asyncio.Event, float], Awaitable[None]] = wait_or_stop) -> None:
    backoff = min_backoff
    while not stop.is_set():
        started = time.monotonic()
        try:
            await src.run(publish, stop)
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("[%s] source failed, restarting in %.0f s", src.name, backoff)
        if time.monotonic() - started > max_backoff:
            backoff = min_backoff  # it ran fine for a while: start the backoff over
        await wait(stop, backoff)
        backoff = min(backoff * 2, max_backoff)
