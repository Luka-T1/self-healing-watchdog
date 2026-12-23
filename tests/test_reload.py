import os
import sys

import pytest

from self_healing_watchdog.cli import build_parser
from self_healing_watchdog.config import ConfigError, load_config
from self_healing_watchdog.incidents import Incident
from self_healing_watchdog.reload import ConfigWatcher
from self_healing_watchdog.watchdog import Watchdog
from tests.test_watchdog import Clock

SLEEPER = '["{python}", "-c", "import time; time.sleep(60)"]'
OTHER_SLEEPER = '["{python}", "-c", "import time; time.sleep(61)"]'


def service(name, command=SLEEPER, extra=""):
    return f"  - name: {name}\n    command: {command}\n    check: {{type: process}}\n{extra}"


def write(path, *services, rules=""):
    body = "interval: 0.1\nreport_dir: " + str(path.parent / "reports") + "\nservices:\n"
    path.write_text(body + "".join(services) + rules, encoding="utf-8")
    # make sure the watcher sees a new stamp even on coarse filesystem clocks
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / "watchdog.yaml"
    write(path, service("keep"), service("drop"), service("swap"))
    wd = Watchdog(load_config(path), clock=Clock())
    watcher = ConfigWatcher(path)
    wd.tick()  # spawn everything
    yield path, wd, watcher
    wd.shutdown()


def pid(wd, name):
    return wd.states[name].proc.proc.pid


def test_watcher_ignores_an_unchanged_file(setup):
    _, _, watcher = setup
    assert watcher.poll() is None


def test_added_removed_changed_and_untouched_services(setup):
    path, wd, watcher = setup
    keep_pid, swap_pid = pid(wd, "keep"), pid(wd, "swap")
    drop_proc = wd.states["drop"].proc
    write(path, service("keep"), service("swap", OTHER_SLEEPER), service("new"))

    summary = wd.reload_from(watcher)
    assert summary == {"added": ["new"], "removed": ["drop"], "restarted": ["swap"], "updated": []}
    assert list(wd.states) == ["keep", "swap", "new"]
    assert not drop_proc.is_alive()

    wd.tick()  # starts the added service and the changed one
    assert pid(wd, "keep") == keep_pid
    assert wd.states["keep"].proc.is_alive()
    assert pid(wd, "swap") != swap_pid
    assert wd.states["swap"].cfg.command[-1] == "import time; time.sleep(61)"
    assert wd.states["new"].proc.is_alive()


def test_settings_change_keeps_process_incident_and_budget(setup):
    path, wd, watcher = setup
    st = wd.states["keep"]
    keep_pid = pid(wd, "keep")
    st.budget.record()
    st.budget.record()
    inc = st.incident = Incident.open("keep")
    extra = "    failure_threshold: 5\n    restart: {max_restarts: 9, backoff_base: 3}\n"
    write(path, service("keep", extra=extra), service("drop"), service("swap"))

    summary = wd.reload_from(watcher)
    assert summary["updated"] == ["keep"] and summary["restarted"] == []
    st = wd.states["keep"]
    assert pid(wd, "keep") == keep_pid
    assert st.cfg.failure_threshold == 5
    assert st.proc.cfg is st.cfg
    assert st.budget.used() == 2 and st.budget.max_restarts == 9
    assert st.backoff.delay(0) == 3
    assert st.incident is inc


def test_changed_rules_are_used_for_the_next_diagnosis(setup):
    path, wd, watcher = setup
    rules = (
        "rules:\n  - {name: plc, pattern: 'PLC offline', category: field-bus-offline,"
        " extra_delay: 4}\n"
    )
    write(path, service("keep"), service("drop"), service("swap"), rules=rules)

    summary = wd.reload_from(watcher)
    assert summary == {"added": [], "removed": [], "restarted": [], "updated": []}
    diag = wd.engine.diagnose(["ERROR: PLC offline"])
    assert diag.category == "field-bus-offline"
    assert wd.engine.extra_delay_for(diag) == 4


def test_invalid_file_keeps_the_old_configuration(setup, caplog):
    path, wd, watcher = setup
    before = wd.config
    keep_pid = pid(wd, "keep")
    path.write_text("services: [\n", encoding="utf-8")

    assert wd.reload_from(watcher) is None
    assert wd.config is before
    assert list(wd.states) == ["keep", "drop", "swap"]
    assert pid(wd, "keep") == keep_pid
    assert "config reload skipped" in caplog.text

    write(path, service("keep"))  # fixing the file applies it on the next poll
    assert wd.reload_from(watcher)["removed"] == ["drop", "swap"]


def test_invalid_rules_leave_everything_untouched(setup):
    path, wd, watcher = setup
    engine = wd.engine
    write(path, service("keep"), rules="rules:\n  - {name: broken, pattern: '(', category: x}\n")

    with pytest.raises(ConfigError):
        wd.apply_config(load_config(path))
    assert wd.engine is engine
    assert list(wd.states) == ["keep", "drop", "swap"]


def test_external_service_switched_to_managed_is_started(tmp_path):
    path = tmp_path / "watchdog.yaml"
    ext = f"  - name: svc\n    restart_command: ['{sys.executable}', '-c', 'pass']\n"
    write(path, ext + "    check: {type: tcp, port: 1}\n")
    wd = Watchdog(load_config(path), clock=Clock())
    watcher = ConfigWatcher(path)
    wd.tick()
    assert wd.states["svc"].proc is None

    write(path, service("svc"))
    assert wd.reload_from(watcher)["restarted"] == ["svc"]
    wd.tick()
    assert wd.states["svc"].proc.is_alive()
    wd.shutdown()


def test_run_accepts_reload_flag():
    args = build_parser().parse_args(["run", "c.yaml", "--reload"])
    assert args.reload is True
    assert build_parser().parse_args(["run", "c.yaml"]).reload is False
