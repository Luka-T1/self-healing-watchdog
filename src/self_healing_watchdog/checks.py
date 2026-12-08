"""Health checks: HTTP URL, TCP port or managed-process liveness."""

from __future__ import annotations

import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

from .config import CheckSpec


@dataclass
class CheckResult:
    ok: bool
    detail: str
    latency_ms: float = 0.0


def check_http(url: str, timeout: float = 2.0) -> CheckResult:
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310
            ms = (time.perf_counter() - start) * 1000
            ok = 200 <= resp.status < 400
            return CheckResult(ok, f"HTTP {resp.status}", ms)
    except urllib.error.HTTPError as exc:
        return CheckResult(False, f"HTTP {exc.code}", (time.perf_counter() - start) * 1000)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return CheckResult(False, f"{type(exc).__name__}: {reason}")


def check_tcp(host: str, port: int, timeout: float = 2.0) -> CheckResult:
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return CheckResult(
                True, f"tcp {host}:{port} open", (time.perf_counter() - start) * 1000
            )
    except OSError as exc:
        return CheckResult(False, f"tcp {host}:{port} unreachable ({exc})")


def run_check(spec: CheckSpec, is_alive: Optional[Callable[[], bool]] = None) -> CheckResult:
    if spec.type == "http":
        return check_http(spec.url or "", spec.timeout)
    if spec.type == "tcp":
        return check_tcp(spec.host, spec.port or 0, spec.timeout)
    alive = bool(is_alive and is_alive())
    return CheckResult(alive, "process running" if alive else "process not running")
