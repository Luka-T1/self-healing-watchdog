import pytest

from self_healing_watchdog.rules import (
    CRASH_LOOP,
    DEPENDENCY_DOWN,
    OOM,
    PORT_IN_USE,
    UNKNOWN,
    RuleEngine,
)


@pytest.mark.parametrize(
    "line,category",
    [
        ("FATAL: MemoryError: Cannot allocate memory", OOM),
        ("kernel: Out of memory: Killed process 4242", OOM),
        ("OSError: [Errno 98] Address already in use", PORT_IN_USE),
        ("listen tcp :8080: bind: EADDRINUSE", PORT_IN_USE),
        ("dial tcp 10.0.0.5:5432: connect: connection refused", DEPENDENCY_DOWN),
    ],
)
def test_default_rules_classify(line, category):
    d = RuleEngine().diagnose(["starting up", line])
    assert d.category == category
    assert line in d.evidence


def test_unknown_when_nothing_matches():
    d = RuleEngine().diagnose(["all good", "heartbeat"])
    assert d.category == UNKNOWN
    assert d.rule is None


def test_crash_loop_only_when_no_rule_matches():
    engine = RuleEngine()
    assert engine.diagnose(["segfault"], recent_restarts=3).category == CRASH_LOOP
    assert engine.diagnose(["MemoryError"], recent_restarts=9).category == OOM


def test_weight_then_match_count_picks_best_rule():
    d = RuleEngine().diagnose(["connection refused", "connection refused", "MemoryError"])
    assert d.category == OOM  # higher weight wins over more matches


def test_custom_rule_overrides_and_extra_delay():
    engine = RuleEngine.from_config(
        [{"name": "plc", "pattern": r"PLC link lost", "category": "plc-offline", "extra_delay": 3}]
    )
    d = engine.diagnose(["PLC link lost on bus 2", "connection refused"])
    assert d.category == "plc-offline"
    assert engine.extra_delay_for(d) == 3.0


def test_invalid_custom_rule_raises():
    with pytest.raises(ValueError):
        RuleEngine.from_config([{"name": "bad", "pattern": "(", "category": "x"}])
