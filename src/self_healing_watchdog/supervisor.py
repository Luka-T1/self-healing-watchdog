"""Managed child process with a rolling log buffer."""

from __future__ import annotations

import contextlib
import os
import subprocess
import threading
from collections import deque
from typing import Optional

from .config import ServiceConfig


class ManagedProcess:
    def __init__(self, cfg: ServiceConfig, buffer_lines: int = 200):
        self.cfg = cfg
        self.lines: deque[str] = deque(maxlen=buffer_lines)
        self.proc: Optional[subprocess.Popen] = None
        self._reader: Optional[threading.Thread] = None
        self._log_fh = None

    def start(self, restart_count: int = 0) -> int:
        assert self.cfg.command, "ManagedProcess needs a command"
        env = {**os.environ, **self.cfg.env, "WATCHDOG_RESTART_COUNT": str(restart_count)}
        env.setdefault("PYTHONUNBUFFERED", "1")
        if self.cfg.log_file:
            self._log_fh = open(self.cfg.log_file, "a", encoding="utf-8")  # noqa: SIM115
        self.proc = subprocess.Popen(
            self.cfg.command,
            cwd=self.cfg.cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self._reader = threading.Thread(target=self._pump, args=(self.proc,), daemon=True)
        self._reader.start()
        return self.proc.pid

    def _pump(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            self.lines.append(line)
            if self._log_fh:
                with contextlib.suppress(ValueError):
                    self._log_fh.write(line + "\n")
                    self._log_fh.flush()

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def exit_code(self) -> Optional[int]:
        return None if self.proc is None else self.proc.poll()

    def stop(self, timeout: float = 3.0) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self._reader is not None:
            self._reader.join(timeout=1.0)
        if self._log_fh:
            self._log_fh.close()
            self._log_fh = None

    def tail(self, n: int = 100) -> list[str]:
        return list(self.lines)[-n:]


def tail_file(path: str, n: int = 100) -> list[str]:
    """Last ``n`` lines of a log file (for external services that write their own logs)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return [ln.rstrip("\r\n") for ln in deque(fh, maxlen=n)]
    except OSError:
        return []
