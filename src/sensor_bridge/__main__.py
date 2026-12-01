from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import tomllib

from . import __version__

DEFAULT_CONFIG = {"aggregator": "/etc/sensor-bridge/aggregator.toml", "scanner": "/etc/sensor-bridge/scanner.toml"}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="sensor-bridge", description="Home sensors -> Home Assistant via MQTT")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="role", required=True)
    for role, help_ in (("aggregator", "central service: raw frames -> HA devices/entities"),
                        ("scanner", "listen to radios, forward raw frames to the aggregator")):
        p = sub.add_parser(role, help=help_)
        p.add_argument("-c", "--config", default=DEFAULT_CONFIG[role])
        p.add_argument("-v", "--verbose", action="store_true")
    mig = sub.add_parser("migrate-config", help="split a v0.x config.toml into aggregator.toml + scanner.toml")
    mig.add_argument("-c", "--config", default="/etc/sensor-bridge/config.toml")
    mig.add_argument("-o", "--out-dir", default=".")
    args = ap.parse_args(argv)

    if args.role == "migrate-config":
        from .migrate import write
        for path in write(args.config, args.out_dir):
            print(f"wrote {path} - review it (devices.names, mqtt.host) before use")
        return

    try:
        with open(args.config, "rb") as f:
            cfg = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise SystemExit(f"cannot load config {args.config}: {e}") from None

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else cfg.get("log_level", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("bleak").setLevel(logging.WARNING)
    logging.info("g2labs-sensor-bridge %s, role %s", __version__, args.role)

    if args.role == "aggregator":
        from .aggregator.service import run
        run(cfg)
    else:
        from .scanner.service import run as run_scanner
        asyncio.run(run_scanner(cfg))


if __name__ == "__main__":
    main()
