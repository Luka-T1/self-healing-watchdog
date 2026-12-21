import random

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


def test_default_jitter_keeps_delays_deterministic():
    b = ExponentialBackoff(base=1, factor=2, maximum=10)
    assert b.jitter == "none"
    assert [b.delay(i) for i in range(6)] == [1, 2, 4, 8, 10, 10]


@pytest.mark.parametrize("mode, low_fraction", [("full", 0.0), ("equal", 0.5)])
def test_jitter_stays_within_bounds_and_cap(mode, low_fraction):
    b = ExponentialBackoff(base=1, factor=2, maximum=10, jitter=mode, rng=random.Random(7))
    for attempt in range(8):
        capped = min(2**attempt, 10)
        for _ in range(200):
            d = b.delay(attempt)
            assert capped * low_fraction <= d <= capped
            assert d <= b.maximum


def test_jitter_actually_spreads_delays():
    b = ExponentialBackoff(base=1, factor=2, maximum=60, jitter="full", rng=random.Random(1))
    assert len({round(b.delay(5), 6) for _ in range(50)}) > 1


@pytest.mark.parametrize("mode", ["full", "equal"])
def test_jitter_is_reproducible_with_a_seed(mode):
    def series(seed):
        b = ExponentialBackoff(base=1, factor=2, maximum=30, jitter=mode, rng=random.Random(seed))
        return [b.delay(i) for i in range(10)]

    assert series(42) == series(42)
    assert series(42) != series(43)


def test_unknown_jitter_mode_rejected():
    with pytest.raises(ValueError):
        ExponentialBackoff(jitter="random")
