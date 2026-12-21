import sys

from self_healing_watchdog.config import CheckSpec, Config, RestartPolicy, ServiceConfig
from self_healing_watchdog.watchdog import Watchdog


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def always_crashing(tmp_path, max_restarts=2) -> Config:
    svc = ServiceConfig(
        name="crasher",
        check=CheckSpec(type="process"),
        command=[sys.executable, "-c", "print('FATAL: MemoryError'); raise SystemExit(1)"],
        startup_grace=0.0,
        restart=RestartPolicy(backoff_base=1, backoff_factor=2, max_restarts=max_restarts),
    )
    return Config(services=[svc], interval=0.1, report_dir=str(tmp_path))


def settle(wd, clock, steps=1):
    """Advance fake time and give the child a moment to exit between ticks."""
    import time

    for _ in range(steps):
        time.sleep(0.4)
        clock.now += 10
        wd.tick()


def test_circuit_opens_after_budget_is_spent_and_report_written(tmp_path):
    clock = Clock()
    wd = Watchdog(always_crashing(tmp_path), clock=clock)
    settle(wd, clock, steps=12)
    st = wd.states["crasher"]
    assert st.circuit_open
    inc = wd.incidents[0]
    assert inc.status == "circuit_open"
    assert inc.restarts == 2
    assert inc.suspected_cause["category"] == "oom"
    assert any(e.kind == "circuit_open" for e in inc.events)
    assert list(tmp_path.glob("*.json")) and list(tmp_path.glob("*.md"))
    wd.shutdown()


def test_backoff_delays_are_recorded_in_timeline(tmp_path):
    clock = Clock()
    wd = Watchdog(always_crashing(tmp_path, max_restarts=3), clock=clock)
    settle(wd, clock, steps=12)
    msgs = [e.message for e in wd.incidents[0].events if e.kind == "restart_scheduled"]
    assert "in 1.0s" in msgs[0] and "in 2.0s" in msgs[1] and "in 4.0s" in msgs[2]
    wd.shutdown()


def test_restart_policy_jitter_reaches_the_backoff(tmp_path):
    cfg = always_crashing(tmp_path)
    cfg.services[0].restart.jitter = "equal"
    wd = Watchdog(cfg, clock=Clock())
    assert wd.states["crasher"].backoff.jitter == "equal"
