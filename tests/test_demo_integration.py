"""End to end: the flaky demo service must be healed by the watchdog."""

import socket
import sys
import time
from pathlib import Path

from self_healing_watchdog.config import CheckSpec, Config, RestartPolicy, ServiceConfig
from self_healing_watchdog.incidents import load_incidents
from self_healing_watchdog.watchdog import Watchdog

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_flaky_service_heals_and_report_names_oom(tmp_path):
    port = free_port()
    svc = ServiceConfig(
        name="flaky",
        command=[
            sys.executable,
            str(ROOT / "examples" / "flaky_service.py"),
            "--port",
            str(port),
            "--fail-starts",
            "2",
        ],
        check=CheckSpec(type="http", url=f"http://127.0.0.1:{port}/health", timeout=1),
        startup_grace=1.0,
        restart=RestartPolicy(backoff_base=0.2, backoff_factor=2, max_restarts=5),
    )
    cfg = Config(services=[svc], interval=0.25, report_dir=str(tmp_path))
    wd = Watchdog(cfg)
    deadline = time.monotonic() + 25
    try:
        while time.monotonic() < deadline:
            wd.tick()
            if wd.incidents and wd.incidents[0].status == "resolved":
                break
            time.sleep(0.25)
    finally:
        wd.shutdown()

    incidents = load_incidents(tmp_path)
    assert incidents, "an incident should have been recorded"
    inc = incidents[0]
    assert inc.status == "resolved"
    assert inc.restarts == 2
    assert inc.suspected_cause["category"] == "oom"
