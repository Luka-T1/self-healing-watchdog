"""Command line interface: ``watchdog run | check | report``."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .config import ConfigError, load_config
from .incidents import load_incidents, render_markdown, render_summary, timeline_svg
from .reload import ConfigWatcher
from .watchdog import Watchdog


def _build_notifier(cfg):
    if cfg.mqtt is None:
        return None
    from .notify_mqtt import MqttNotifier  # optional dependency, imported lazily

    return MqttNotifier(cfg.mqtt)


def cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    wd = Watchdog(cfg, notifier=_build_notifier(cfg))
    watcher = ConfigWatcher(args.config) if args.reload else None
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    print(
        f"watchdog {__version__}: monitoring {len(cfg.services)} service(s)"
        f"{', reloading on config changes' if watcher else ''}, Ctrl+C to stop",
        flush=True,
    )
    wd.run(duration=args.duration, stop=stop, watcher=watcher)
    print(f"{len(wd.incidents)} incident(s) recorded in {wd.config.report_dir}/")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    results = Watchdog(cfg).check_once()
    for name, res in results.items():
        print(f"{'OK  ' if res.ok else 'FAIL'} {name}: {res.detail}")
    return 0 if all(r.ok for r in results.values()) else 1


def cmd_report(args: argparse.Namespace) -> int:
    incidents = load_incidents(args.dir)
    if args.incident:
        incidents = [i for i in incidents if i.id == args.incident]
    if not incidents:
        print(f"no incidents found in {args.dir}", file=sys.stderr)
        return 1
    if args.svg:
        Path(args.svg).write_text(timeline_svg(incidents[-1]), encoding="utf-8")
        print(f"timeline written to {args.svg}", file=sys.stderr)
    if args.format == "json":
        import json

        print(json.dumps([i.to_dict() for i in incidents], indent=2, ensure_ascii=False))
    else:
        print(render_markdown(incidents[0]) if len(incidents) == 1 else render_summary(incidents))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="watchdog", description="Self-healing service watchdog.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="monitor and heal the services in a config file")
    run.add_argument("config")
    run.add_argument("--duration", type=float, help="stop after N seconds (default: run forever)")
    run.add_argument(
        "--reload",
        action="store_true",
        help="watch the config file and apply changes without stopping the watchdog",
    )
    run.set_defaults(func=cmd_run)

    chk = sub.add_parser("check", help="one-shot health check, exit code 1 if any service is down")
    chk.add_argument("config")
    chk.set_defaults(func=cmd_check)

    rep = sub.add_parser("report", help="print incident reports from a reports directory")
    rep.add_argument("dir", nargs="?", default="reports")
    rep.add_argument("--format", choices=["md", "json"], default="md")
    rep.add_argument("--incident", help="only this incident id")
    rep.add_argument("--svg", help="also write an SVG timeline of the latest incident to PATH")
    rep.set_defaults(func=cmd_report)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
