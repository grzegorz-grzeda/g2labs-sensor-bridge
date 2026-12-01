"""Scanner -> aggregator MQTT contract v1 (see docs/mqtt-contract.md).

Topic layout and payload (de)serialisation shared by both roles. No MQTT client here - pure functions.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field

from .model import Reading

KINDS = ("ble", "rtl433", "reading")
RESERVED_NAMES = {"aggregator"}
_SCANNER_RE = re.compile(r"^[a-z0-9_]{1,64}$")
_DEVICE_RE = re.compile(r"^[a-z0-9_]+$")
_MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
_HEX_RE = re.compile(r"^(?:[0-9a-f]{2})*$")
_BASE_UUID = "-0000-1000-8000-00805f9b34fb"
_UUID16_RE = re.compile(r"^[0-9a-f]{4}$")
_UUID128_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def scanner_name(s: str) -> str:
    """Default scanner name from a hostname: lowercase, other characters -> '_'."""
    return re.sub(r"[^a-z0-9_]+", "_", s.lower()).strip("_")[:64] or "scanner"


def valid_scanner(name: str) -> bool:
    return bool(_SCANNER_RE.match(name)) and name not in RESERVED_NAMES


@dataclass(frozen=True)
class Topics:
    base: str = "sensor-bridge"

    def status(self, scanner: str) -> str:
        return f"{self.base}/bridge/{scanner}/status"

    def info(self, scanner: str) -> str:
        return f"{self.base}/bridge/{scanner}/info"

    def raw(self, scanner: str, kind: str) -> str:
        return f"{self.base}/raw/{scanner}/{kind}"

    @property
    def aggregator_status(self) -> str:
        return f"{self.base}/aggregator/status"

    @property
    def subscriptions(self) -> list[str]:
        return [f"{self.base}/raw/+/+", f"{self.base}/bridge/+/+"]

    def parse(self, topic: str) -> tuple[str, str, str] | None:
        """'<base>/raw/<scanner>/<kind>' or '<base>/bridge/<scanner>/<status|info>' -> (group, scanner, leaf)."""
        prefix = self.base + "/"
        if not topic.startswith(prefix):
            return None
        parts = topic[len(prefix):].split("/")
        if len(parts) == 3 and parts[0] in ("raw", "bridge"):
            return parts[0], parts[1], parts[2]
        return None


# ---------------------------------------------------------------------------------------------- BLE

def normalize_uuid(u: str) -> str:
    u = u.lower()
    if _UUID16_RE.match(u):
        return f"0000{u}{_BASE_UUID}"
    if _UUID128_RE.match(u):
        return u
    raise ValueError(f"bad UUID {u!r}")


def short_uuid(u: str) -> str:
    u = u.lower()
    if u.startswith("0000") and u.endswith(_BASE_UUID):
        return u[4:8]
    return u


def _hex(v) -> bytes:
    if not isinstance(v, str) or not _HEX_RE.match(v.lower()):
        raise ValueError(f"bad hex {v!r}")
    return bytes.fromhex(v)


def _number(v, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"bad {what} {v!r}")
    return v


@dataclass(frozen=True)
class BleAdvert:
    mac: str                                   # "A4:C1:38:12:34:56"
    rssi: float
    service_data: dict[str, bytes] = field(default_factory=dict)       # 128-bit lowercase UUID -> payload
    manufacturer_data: dict[int, bytes] = field(default_factory=dict)  # company id -> payload


def encode_advert(a: BleAdvert) -> dict:
    obj: dict = {"mac": a.mac.upper(), "rssi": a.rssi}
    if a.service_data:
        obj["service_data"] = {short_uuid(k): v.hex() for k, v in a.service_data.items()}
    if a.manufacturer_data:
        obj["manufacturer_data"] = {f"{k:04x}": v.hex() for k, v in a.manufacturer_data.items()}
    return obj


def decode_advert(obj) -> BleAdvert:
    if not isinstance(obj, dict):
        raise ValueError("advert must be an object")
    mac = obj.get("mac")
    if not isinstance(mac, str) or not _MAC_RE.match(mac.upper()):
        raise ValueError(f"bad mac {mac!r}")
    rssi = _number(obj.get("rssi"), "rssi")
    sd_raw, md_raw = obj.get("service_data") or {}, obj.get("manufacturer_data") or {}
    if not isinstance(sd_raw, dict) or not isinstance(md_raw, dict):
        raise ValueError("service_data / manufacturer_data must be objects")
    sd = {normalize_uuid(k): _hex(v) for k, v in sd_raw.items()}
    md = {}
    for k, v in md_raw.items():
        if not isinstance(k, str) or not _UUID16_RE.match(k.lower()):
            raise ValueError(f"bad company id {k!r}")
        md[int(k, 16)] = _hex(v)
    if not sd and not md:
        raise ValueError("advert without service_data or manufacturer_data")
    return BleAdvert(mac.upper(), rssi, sd, md)


# ------------------------------------------------------------------------------------------ reading

def encode_reading(r: Reading) -> dict:
    obj: dict = {"device_id": r.device_id, "values": dict(r.values)}
    if r.model:
        obj["model"] = r.model
    if r.manufacturer:
        obj["manufacturer"] = r.manufacturer
    if r.default_name:
        obj["name"] = r.default_name
    if r.aliases:
        obj["aliases"] = list(r.aliases)
    if r.counter is not None:
        obj["counter"] = r.counter
    return obj


def decode_reading(obj) -> Reading:
    if not isinstance(obj, dict):
        raise ValueError("reading must be an object")
    dev = obj.get("device_id")
    if not isinstance(dev, str) or not _DEVICE_RE.match(dev):
        raise ValueError(f"bad device_id {dev!r}")
    values = obj.get("values")
    if not isinstance(values, dict) or not values:
        raise ValueError("values must be a non-empty object")
    values = {k: _number(v, f"value {k}") for k, v in values.items()}
    aliases = obj.get("aliases", [])
    if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
        raise ValueError("aliases must be a list of strings")
    counter = obj.get("counter")
    if counter is not None and (isinstance(counter, bool) or not isinstance(counter, int)):
        raise ValueError("counter must be an integer")
    strs = {k: obj.get(k, "") for k in ("model", "manufacturer", "name")}
    if not all(isinstance(v, str) for v in strs.values()):
        raise ValueError("model / manufacturer / name must be strings")
    return Reading(source="reading", device_id=dev, values=values, model=strs["model"],
                   manufacturer=strs["manufacturer"], default_name=strs["name"],
                   aliases=tuple(aliases), counter=counter)  # Reading rejects unknown metric keys


def items(payload: bytes) -> list:
    """A message carries one object or an array of them (batching)."""
    try:
        data = json.loads(payload)
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError(f"not JSON: {e}") from None
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return data
    raise ValueError("payload must be a JSON object or array")
