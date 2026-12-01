"""Runs rtl_433 and forwards each JSON event as a raw frame (decoding happens in the aggregator)."""
from __future__ import annotations

import asyncio
import json
import logging

from .base import Publish, Source, wait_or_stop

log = logging.getLogger(__name__)

DEFAULT_COMMAND = ["rtl_433", "-C", "si", "-F", "json", "-M", "level"]


class Rtl433Source(Source):
    type = "rtl433"

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.command = cfg.get("command", DEFAULT_COMMAND)

    async def run(self, publish: Publish, stop: asyncio.Event) -> None:
        backoff = 1
        while not stop.is_set():
            log.info("[%s] starting: %s", self.name, " ".join(self.command))
            try:
                proc = await asyncio.create_subprocess_exec(
                    *self.command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            except FileNotFoundError:
                log.error("[%s] %s not found - source disabled", self.name, self.command[0])
                return
            stop_task = asyncio.create_task(stop.wait())
            try:
                while True:
                    line_task = asyncio.create_task(proc.stdout.readline())
                    done, _ = await asyncio.wait({line_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
                    if stop_task in done:
                        line_task.cancel()
                        break
                    line = line_task.result()
                    if not line:
                        break  # process exited
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(ev, dict) and "model" in ev:
                        publish("rtl433", ev)
                        backoff = 1
            finally:
                stop_task.cancel()
                if proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
            if not stop.is_set():
                log.warning("[%s] rtl_433 exited (%s), restarting in %ss", self.name, proc.returncode, backoff)
                await wait_or_stop(stop, backoff)
                backoff = min(backoff * 2, 60)
