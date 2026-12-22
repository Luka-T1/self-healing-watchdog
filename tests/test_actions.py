import sys

import pytest

from self_healing_watchdog.config import ActionSpec, ConfigError, parse_config
from self_healing_watchdog.incidents import Incident, render_markdown, timeline_svg
from self_healing_watchdog.rules import Diagnosis
from self_healing_watchdog.watchdog import Watchdog

from .test_watchdog import Clock, always_crashing, settle

PY = sys.executable


def _service(actions):
    return {"services": [{"name": "a", "command": "x", "check": {"port": 1}, "actions": actions}]}


def _watchdog(tmp_path, actions):
    cfg = always_crashing(tmp_path)
    cfg.services[0].actions = actions
    wd = Watchdog(cfg, clock=Clock())
    st = wd.states["crasher"]
    st.incident = Incident.open("crasher")
    return wd, st


def _diag(category):
    return Diagnosis(category=category, summary="test")


# ------------------------------------------------------------------ config
def test_actions_default_to_empty():
    cfg = parse_config(_service(None))
    assert cfg.services[0].actions == {}


def test_actions_accept_string_list_and_mapping():
    cfg = parse_config(
        _service(
            {
                "stale-lock": "rm -f app.lock",
                "disk-full": ["{python}", "cleanup.py"],
                "oom": {"command": "free-cache", "timeout": 5},
            }
        )
    )
    actions = cfg.services[0].actions
    assert actions["stale-lock"] == ActionSpec(["rm", "-f", "app.lock"], 30.0)
    assert actions["disk-full"].command == [PY, "cleanup.py"]
    assert actions["oom"] == ActionSpec(["free-cache"], 5.0)


@pytest.mark.parametrize(
    "actions",
    [
        ["rm -f app.lock"],  # not a mapping
        {"oom": ""},  # empty command
        {"oom": 42},  # wrong type
        {"oom": {"timeout": 5}},  # missing command
        {"oom": {"command": "x", "retries": 2}},  # unknown key
        {"oom": {"command": "x", "timeout": 0}},  # non-positive timeout
        {"oom": {"command": "x", "timeout": "soon"}},  # non-numeric timeout
        {"": "x"},  # empty category
    ],
)
def test_invalid_actions_rejected(actions):
    with pytest.raises(ConfigError, match="actions"):
        parse_config(_service(actions))


# --------------------------------------------------------------- execution
def test_matching_category_runs_command(tmp_path):
    marker = tmp_path / "ran.txt"
    code = f"open(r'{marker}', 'w').write('ok')"
    wd, st = _watchdog(tmp_path, {"oom": ActionSpec([PY, "-c", code], 10)})
    wd._run_action(st, _diag("oom"))
    assert marker.read_text() == "ok"
    (event,) = [e for e in st.incident.events if e.kind == "action"]
    assert event.data["exit_code"] == 0 and event.data["timed_out"] is False
    assert event.data["category"] == "oom"


def test_no_matching_category_runs_nothing(tmp_path):
    marker = tmp_path / "ran.txt"
    code = f"open(r'{marker}', 'w').write('ok')"
    wd, st = _watchdog(tmp_path, {"disk-full": ActionSpec([PY, "-c", code], 10)})
    wd._run_action(st, _diag("oom"))
    assert not marker.exists()
    assert not [e for e in st.incident.events if e.kind == "action"]


def test_failing_command_records_exit_code(tmp_path):
    wd, st = _watchdog(tmp_path, {"oom": ActionSpec([PY, "-c", "raise SystemExit(3)"], 10)})
    wd._run_action(st, _diag("oom"))
    (event,) = [e for e in st.incident.events if e.kind == "action"]
    assert event.data["exit_code"] == 3
    assert "exited with code 3" in event.message


def test_timeout_is_recorded(tmp_path):
    wd, st = _watchdog(
        tmp_path, {"oom": ActionSpec([PY, "-c", "import time; time.sleep(10)"], 0.5)}
    )
    wd._run_action(st, _diag("oom"))
    (event,) = [e for e in st.incident.events if e.kind == "action"]
    assert event.data["timed_out"] is True and event.data["exit_code"] is None
    assert "timed out" in event.message


def test_missing_executable_is_recorded(tmp_path):
    wd, st = _watchdog(tmp_path, {"oom": ActionSpec(["no-such-binary-xyz"], 5)})
    wd._run_action(st, _diag("oom"))
    (event,) = [e for e in st.incident.events if e.kind == "action"]
    assert "could not start" in event.message and event.data["error"]


def test_failed_action_does_not_block_restart(tmp_path):
    cfg = always_crashing(tmp_path, max_restarts=2)
    cfg.services[0].actions = {"oom": ActionSpec([PY, "-c", "raise SystemExit(1)"], 10)}
    clock = Clock()
    wd = Watchdog(cfg, clock=clock)
    settle(wd, clock, steps=8)
    inc = wd.incidents[0]
    kinds = [e.kind for e in inc.events]
    assert kinds.index("action") < kinds.index("restart_scheduled")
    assert inc.restarts == 2
    wd.shutdown()


# ----------------------------------------------------------------- reports
def test_action_appears_in_reports(tmp_path):
    wd, st = _watchdog(tmp_path, {"oom": ActionSpec([PY, "-c", "raise SystemExit(2)"], 10)})
    wd._run_action(st, _diag("oom"))
    inc = st.incident
    md = render_markdown(inc)
    assert "## Remediation actions" in md and "exit code 2" in md
    assert "Remediation action" in timeline_svg(inc)
    json_event = [e for e in inc.to_dict()["events"] if e["kind"] == "action"][0]
    assert json_event["data"]["exit_code"] == 2
