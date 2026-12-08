"""Notification hooks. The base class is a no-op; see ``MqttNotifier`` for the extra."""

from __future__ import annotations

from typing import Any


class Notifier:
    """Receives every incident event as a plain dict. Subclasses must never raise."""

    def notify(self, event: dict[str, Any]) -> None:  # pragma: no cover - trivial
        return None

    def close(self) -> None:  # pragma: no cover - trivial
        return None
