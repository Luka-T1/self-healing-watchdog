"""Optional MQTT notification hook (``pip install self-healing-watchdog[mqtt]``)."""

from __future__ import annotations

import json
import logging
from typing import Any

from .config import MqttConfig
from .notify import Notifier

log = logging.getLogger("watchdog.mqtt")


def build_payload(event: dict[str, Any]) -> str:
    return json.dumps(event, default=str, ensure_ascii=False)


class MqttNotifier(Notifier):
    """Publishes each incident event as JSON on ``<topic>/<service>``."""

    def __init__(self, cfg: MqttConfig, client: Any = None):
        self.cfg = cfg
        if client is None:
            try:
                import paho.mqtt.client as mqtt
            except ImportError as exc:  # pragma: no cover - depends on environment
                raise RuntimeError(
                    "MQTT support needs the optional dependency: pip install "
                    "'self-healing-watchdog[mqtt]'"
                ) from exc
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.client_id)
            client.connect(cfg.host, cfg.port, keepalive=30)
            client.loop_start()
        self.client = client

    def notify(self, event: dict[str, Any]) -> None:
        topic = f"{self.cfg.topic}/{event.get('service', 'unknown')}"
        try:
            self.client.publish(topic, build_payload(event), qos=1)
        except Exception:  # a broken broker must never take the watchdog down
            log.exception("MQTT publish failed")

    def close(self) -> None:
        stop = getattr(self.client, "loop_stop", None)
        if stop:
            stop()
        disconnect = getattr(self.client, "disconnect", None)
        if disconnect:
            disconnect()
