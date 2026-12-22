"""YAML configuration loading and validation."""

from __future__ import annotations

import os
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from .backoff import JITTER_MODES


class ConfigError(ValueError):
    """Raised when the configuration file is invalid."""


@dataclass
class RestartPolicy:
    backoff_base: float = 1.0
    backoff_factor: float = 2.0
    backoff_max: float = 60.0
    max_restarts: int = 5
    window: float = 300.0
    cooldown: Optional[float] = None  # None: circuit stays open until operator action
    crash_loop_threshold: int = 3
    jitter: str = "none"  # none, full or equal; see ExponentialBackoff


@dataclass
class CheckSpec:
    type: str  # "http" | "tcp" | "process"
    url: Optional[str] = None
    host: str = "127.0.0.1"
    port: Optional[int] = None
    timeout: float = 2.0


@dataclass
class ActionSpec:
    """A command run before a restart when the diagnosis matches its category."""

    command: list[str]
    timeout: float = 30.0


@dataclass
class ServiceConfig:
    name: str
    check: CheckSpec
    command: Optional[list[str]] = None
    restart_command: Optional[list[str]] = None
    cwd: Optional[str] = None
    env: dict[str, str] = field(default_factory=dict)
    log_file: Optional[str] = None
    startup_grace: float = 1.0
    failure_threshold: int = 2
    restart: RestartPolicy = field(default_factory=RestartPolicy)
    actions: dict[str, ActionSpec] = field(default_factory=dict)


@dataclass
class MqttConfig:
    host: str
    port: int = 1883
    topic: str = "watchdog/events"
    client_id: str = "self-healing-watchdog"


@dataclass
class Config:
    services: list[ServiceConfig]
    interval: float = 5.0
    report_dir: str = "reports"
    rules: list[dict[str, Any]] = field(default_factory=list)
    mqtt: Optional[MqttConfig] = None


def _split_command(value: Any, where: str) -> list[str]:
    if isinstance(value, str):
        parts = shlex.split(value, posix=os.name != "nt")
    elif isinstance(value, list) and all(isinstance(v, (str, int)) for v in value):
        parts = [str(v) for v in value]
    else:
        raise ConfigError(f"{where}: command must be a string or a list")
    if not parts:
        raise ConfigError(f"{where}: command is empty")
    return [sys.executable if p == "{python}" else p for p in parts]


def _check_from(raw: dict[str, Any], where: str, managed: bool) -> CheckSpec:
    if "check" not in raw:
        raise ConfigError(f"{where}: missing 'check'")
    c = raw["check"]
    if not isinstance(c, dict):
        raise ConfigError(f"{where}.check must be a mapping")
    ctype = c.get("type") or ("http" if "url" in c else "tcp" if "port" in c else "process")
    if ctype not in ("http", "tcp", "process"):
        raise ConfigError(f"{where}.check.type must be http, tcp or process")
    if ctype == "http" and not c.get("url"):
        raise ConfigError(f"{where}.check: http check needs 'url'")
    if ctype == "tcp" and not c.get("port"):
        raise ConfigError(f"{where}.check: tcp check needs 'port'")
    if ctype == "process" and not managed:
        raise ConfigError(f"{where}.check: process check needs a 'command' (managed service)")
    return CheckSpec(
        type=ctype,
        url=c.get("url"),
        host=str(c.get("host", "127.0.0.1")),
        port=int(c["port"]) if c.get("port") else None,
        timeout=float(c.get("timeout", 2.0)),
    )


def _actions_from(raw: Any, where: str) -> dict[str, ActionSpec]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}.actions must be a mapping from category to command")
    actions = {}
    for category, spec in raw.items():
        if not isinstance(category, str) or not category.strip():
            raise ConfigError(f"{where}.actions: category names must be non-empty strings")
        at = f"{where}.actions.{category}"
        if isinstance(spec, dict):
            unknown = set(spec) - {"command", "timeout"}
            if unknown:
                raise ConfigError(f"{at}: unknown keys {sorted(unknown)}")
            if "command" not in spec:
                raise ConfigError(f"{at}: missing 'command'")
            try:
                timeout = float(spec.get("timeout", 30.0))
            except (TypeError, ValueError) as exc:
                raise ConfigError(f"{at}.timeout must be a number") from exc
            command = _split_command(spec["command"], at)
        else:
            command, timeout = _split_command(spec, at), 30.0
        if timeout <= 0:
            raise ConfigError(f"{at}.timeout must be > 0")
        actions[category] = ActionSpec(command=command, timeout=timeout)
    return actions


def _service_from(raw: Any, idx: int) -> ServiceConfig:
    where = f"services[{idx}]"
    if not isinstance(raw, dict) or not raw.get("name"):
        raise ConfigError(f"{where}: each service needs a 'name'")
    where = f"service '{raw['name']}'"
    command = _split_command(raw["command"], where) if raw.get("command") else None
    restart_command = (
        _split_command(raw["restart_command"], where) if raw.get("restart_command") else None
    )
    if not command and not restart_command:
        raise ConfigError(f"{where}: needs 'command' (managed) or 'restart_command' (external)")
    policy_raw = raw.get("restart", {}) or {}
    unknown = set(policy_raw) - set(RestartPolicy.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"{where}.restart: unknown keys {sorted(unknown)}")
    policy = RestartPolicy(**policy_raw)
    if policy.max_restarts < 1:
        raise ConfigError(f"{where}.restart.max_restarts must be >= 1")
    if policy.jitter not in JITTER_MODES:
        raise ConfigError(
            f"{where}.restart.jitter must be one of {', '.join(JITTER_MODES)},"
            f" got {policy.jitter!r}"
        )
    return ServiceConfig(
        name=str(raw["name"]),
        check=_check_from(raw, where, managed=command is not None),
        command=command,
        restart_command=restart_command,
        cwd=raw.get("cwd"),
        env={str(k): str(v) for k, v in (raw.get("env") or {}).items()},
        log_file=raw.get("log_file"),
        startup_grace=float(raw.get("startup_grace", 1.0)),
        failure_threshold=int(raw.get("failure_threshold", 2)),
        restart=policy,
        actions=_actions_from(raw.get("actions"), where),
    )


def parse_config(data: Any) -> Config:
    if not isinstance(data, dict) or not data.get("services"):
        raise ConfigError("config must be a mapping with a non-empty 'services' list")
    services = [_service_from(s, i) for i, s in enumerate(data["services"])]
    names = [s.name for s in services]
    if len(set(names)) != len(names):
        raise ConfigError("service names must be unique")
    mqtt = None
    if data.get("mqtt"):
        m = data["mqtt"]
        if not m.get("host"):
            raise ConfigError("mqtt.host is required")
        mqtt = MqttConfig(
            host=m["host"],
            port=int(m.get("port", 1883)),
            topic=m.get("topic", "watchdog/events"),
            client_id=m.get("client_id", "self-healing-watchdog"),
        )
    return Config(
        services=services,
        interval=float(data.get("interval", 5.0)),
        report_dir=str(data.get("report_dir", "reports")),
        rules=list(data.get("rules") or []),
        mqtt=mqtt,
    )


def load_config(path: str | Path) -> Config:
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    return parse_config(data)
