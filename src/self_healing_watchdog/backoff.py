"""Exponential backoff and a restart budget acting as a circuit breaker."""

from __future__ import annotations

import random
import time
from collections import deque
from typing import Callable, Optional

JITTER_MODES = ("none", "full", "equal")


class ExponentialBackoff:
    """delay(attempt) = min(base * factor**attempt, maximum); attempt starts at 0.

    ``jitter`` spreads restarts of services that failed together:

    - ``none``: the capped delay itself (deterministic, the default);
    - ``full``: uniform in ``[0, delay]``;
    - ``equal``: ``delay / 2`` plus uniform in ``[0, delay / 2]``.

    Pass ``rng`` (a ``random.Random``) to make jittered delays reproducible.
    """

    def __init__(
        self,
        base: float = 1.0,
        factor: float = 2.0,
        maximum: float = 60.0,
        jitter: str = "none",
        rng: Optional[random.Random] = None,
    ):
        if base < 0 or factor < 1 or maximum < base:
            raise ValueError("require base >= 0, factor >= 1 and maximum >= base")
        if jitter not in JITTER_MODES:
            raise ValueError(f"jitter must be one of {', '.join(JITTER_MODES)}")
        self.base = base
        self.factor = factor
        self.maximum = maximum
        self.jitter = jitter
        self._rng = rng if rng is not None else random.Random()

    def delay(self, attempt: int) -> float:
        if attempt < 0:
            raise ValueError("attempt must be >= 0")
        capped = min(self.base * (self.factor**attempt), self.maximum)
        if self.jitter == "full":
            return self._rng.uniform(0.0, capped)
        if self.jitter == "equal":
            half = capped / 2
            return half + self._rng.uniform(0.0, half)
        return capped


class RestartBudget:
    """Allows at most ``max_restarts`` restarts inside a sliding ``window`` (seconds).

    When the budget is exhausted the circuit is *tripped*: ``allow()`` returns False.
    With ``cooldown`` set, the circuit closes again (history cleared) after that many
    seconds; otherwise it stays open until ``reset()`` is called.
    """

    def __init__(
        self,
        max_restarts: int = 5,
        window: float = 300.0,
        cooldown: Optional[float] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.max_restarts = max_restarts
        self.window = window
        self.cooldown = cooldown
        self._clock = clock
        self._history: deque[float] = deque()
        self.tripped_at: Optional[float] = None

    def _prune(self, now: float) -> None:
        while self._history and now - self._history[0] >= self.window:
            self._history.popleft()

    def used(self) -> int:
        self._prune(self._clock())
        return len(self._history)

    @property
    def tripped(self) -> bool:
        return self.tripped_at is not None

    def allow(self) -> bool:
        now = self._clock()
        if self.tripped_at is not None:
            if self.cooldown is not None and now - self.tripped_at >= self.cooldown:
                self.reset()
            else:
                return False
        self._prune(now)
        if len(self._history) >= self.max_restarts:
            self.tripped_at = now
            return False
        return True

    def record(self) -> None:
        self._history.append(self._clock())

    def reset(self) -> None:
        self._history.clear()
        self.tripped_at = None
