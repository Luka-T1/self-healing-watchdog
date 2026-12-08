import pytest

from self_healing_watchdog.backoff import ExponentialBackoff, RestartBudget


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_backoff_grows_exponentially_and_caps():
    b = ExponentialBackoff(base=1, factor=2, maximum=10)
    assert [b.delay(i) for i in range(6)] == [1, 2, 4, 8, 10, 10]


def test_backoff_rejects_bad_input():
    with pytest.raises(ValueError):
        ExponentialBackoff(base=5, factor=2, maximum=1)
    with pytest.raises(ValueError):
        ExponentialBackoff().delay(-1)


def test_budget_trips_after_max_restarts():
    clock = FakeClock()
    budget = RestartBudget(max_restarts=2, window=60, clock=clock)
    for _ in range(2):
        assert budget.allow()
        budget.record()
    assert not budget.allow()
    assert budget.tripped


def test_budget_window_slides():
    clock = FakeClock()
    budget = RestartBudget(max_restarts=2, window=60, clock=clock)
    budget.record()
    clock.now = 30
    budget.record()
    clock.now = 61  # first restart left the window
    assert budget.used() == 1
    assert budget.allow()


def test_circuit_stays_open_without_cooldown_and_closes_with_it():
    clock = FakeClock()
    permanent = RestartBudget(max_restarts=1, window=1000, clock=clock)
    permanent.record()
    assert not permanent.allow()
    clock.now = 5000
    assert not permanent.allow()
    permanent.reset()
    assert permanent.allow()

    cooled = RestartBudget(max_restarts=1, window=1000, cooldown=30, clock=clock)
    clock.now = 0
    cooled.record()
    assert not cooled.allow()
    clock.now = 31
    assert cooled.allow()
    assert cooled.used() == 0
