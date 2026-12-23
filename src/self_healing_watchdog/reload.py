"""Hot reload: poll the config file and hand over a new, validated configuration."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

from .config import Config, ConfigError, load_config

log = logging.getLogger("watchdog")


class ConfigWatcher:
    """Detects changes to a config file by polling its modification time and size.

    Polling behaves the same on Windows and Linux and needs no extra dependency. The
    watcher is called between ticks, so a reload never interrupts a check.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._stamp = self._read_stamp()

    def _read_stamp(self) -> Optional[tuple[int, int]]:
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def poll(self) -> Optional[Config]:
        """Return the new configuration if the file changed and is valid, else ``None``.

        An invalid or unreadable file is logged and skipped; the caller keeps running with
        its current configuration. The same broken file is reported only once, and the next
        save triggers a new attempt.
        """
        stamp = self._read_stamp()
        if stamp is None or stamp == self._stamp:
            return None
        self._stamp = stamp
        try:
            return load_config(self.path)
        except ConfigError as exc:
            log.error("config reload skipped, keeping the current configuration: %s", exc)
            return None
