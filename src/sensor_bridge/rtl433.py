"""rtl_433 event decoding (aggregator side).

Scanners forward `rtl_433 -C si -F json -M level` events as is; this maps their JSON fields onto METRICS.
Sensors with a random id per battery change can be followed with learn mode, see rtl433_learn.py.
"""
from __future__ import annotations

import logging
import re
import time

from .model import Reading
from .rtl433_learn import Learner

log = logging.getLogger(__name__)

# rtl_433 field -> (metric key, converter)
FIELD_MAP = {
    "temperature_C": ("temperature", lambda v: round(float(v), 2)),
    "temperature_F": ("temperature", lambda v: round((float(v) - 32) * 5 / 9, 2)),
    "humidity": ("humidity", float),
    "pressure_hPa": ("pressure", float),
    "wind_avg_km_h": ("wind_speed", float),
    "wind_avg_m_s": ("wind_speed", lambda v: round(float(v) * 3.6, 1)),
    "wind_max_km_h": ("wind_gust", float),
    "wind_max_m_s": ("wind_gust", lambda v: round(float(v) * 3.6, 1)),
    "wind_dir_deg": ("wind_direction", float),
    "uv": ("uv_index", float),
    "rain_mm": ("rain", float),
    "rssi": ("rssi", float),
}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def parse_event(ev: dict, learner: Learner | None = None) -> Reading | None:
    model = ev.get("model")
    if not model or "id" not in ev:
        return None
    values: dict[str, float] = {}
    for field, (key, conv) in FIELD_MAP.items():
        if field in ev and key not in values:
            values[key] = conv(ev[field])
    if not set(values) - {"rssi"}:
        return None
    channel = str(ev["channel"]) if "channel" in ev else None
    ident = f"{ev['id']}" + (f"_ch{channel}" if channel is not None else "")
    alias = f"{model}/{ev['id']}" + (f"/{channel}" if channel is not None else "")

    slot = learner.match(model, str(ev["id"]), channel) if learner else None
    if slot is not None:
        return Reading(
            source="rtl433",
            device_id=slot.device_id,  # stable across id changes
            values=values,
            model=model,
            manufacturer=model.split("-")[0],
            default_name=f"{model} ch{channel}" if channel is not None else model,
            aliases=(slot.key, alias),
        )
    return Reading(
        source="rtl433",
        device_id=f"rtl433_{_slug(model)}_{_slug(ident)}",
        values=values,
        model=model,
        manufacturer=model.split("-")[0],
        default_name=f"{model} {ident}",
        aliases=(alias,),
    )


class FrameMerger:
    """Many weather stations (e.g. Bresser 5/6/7-in-1) alternate message types: one frame carries
    temperature/humidity, the next one wind/rain. Keep the last value of every metric per device and
    emit the union, so HA always gets complete state. Values older than `max_age` are dropped."""

    def __init__(self, max_age: float = 900, clock=time.monotonic):
        self.max_age = max_age
        self.clock = clock
        self._cache: dict[str, dict[str, tuple[float, float]]] = {}

    def merge(self, r: Reading) -> Reading:
        now = self.clock()
        cache = self._cache.setdefault(r.device_id, {})
        for k, v in r.values.items():
            cache[k] = (v, now)
        for k in [k for k, (_, ts) in cache.items() if now - ts > self.max_age]:
            del cache[k]
        r.values = {k: v for k, (v, _) in cache.items()}
        return r
