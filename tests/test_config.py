import pytest

from self_healing_watchdog.config import ConfigError, parse_config


def test_parse_minimal_http_service():
    cfg = parse_config(
        {"services": [{"name": "api", "command": "echo hi", "check": {"url": "http://x/h"}}]}
    )
    svc = cfg.services[0]
    assert svc.check.type == "http"
    assert svc.command == ["echo", "hi"]
    assert svc.restart.max_restarts == 5


def test_tcp_check_inferred_from_port():
    cfg = parse_config(
        {"services": [{"name": "db", "restart_command": "true", "check": {"port": 5432}}]}
    )
    assert cfg.services[0].check.type == "tcp"
    assert cfg.services[0].check.port == 5432


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"services": [{"name": "a", "check": {"port": 1}}]},  # no command/restart_command
        {"services": [{"name": "a", "restart_command": "x", "check": {"type": "process"}}]},
        {
            "services": [
                {"name": "a", "command": "x", "check": {"port": 1}},
                {"name": "a", "command": "x", "check": {"port": 1}},
            ]
        },
    ],
)
def test_invalid_configs_rejected(data):
    with pytest.raises(ConfigError):
        parse_config(data)


def _service_with_restart(restart):
    return {"services": [{"name": "a", "command": "x", "check": {"port": 1}, "restart": restart}]}


def test_jitter_defaults_to_none_and_accepts_known_modes():
    assert parse_config(_service_with_restart({})).services[0].restart.jitter == "none"
    for mode in ("none", "full", "equal"):
        cfg = parse_config(_service_with_restart({"jitter": mode}))
        assert cfg.services[0].restart.jitter == mode


def test_unknown_jitter_mode_is_a_config_error():
    with pytest.raises(ConfigError, match="jitter"):
        parse_config(_service_with_restart({"jitter": "sometimes"}))
