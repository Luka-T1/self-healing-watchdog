"""Pluggable regex rule engine mapping recent log lines to a root-cause category."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

OOM = "oom"
PORT_IN_USE = "port-in-use"
DEPENDENCY_DOWN = "dependency-down"
CRASH_LOOP = "crash-loop"
DISK_FULL = "disk-full"
PERMISSION = "permission-denied"
CONFIG_ERROR = "config-error"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: str
    category: str
    description: str = ""
    weight: int = 1
    extra_delay: float = 0.0  # additional seconds to wait before remediating

    def regex(self) -> re.Pattern[str]:
        return re.compile(self.pattern, re.IGNORECASE)


DEFAULT_RULES: tuple[Rule, ...] = (
    Rule(
        "oom",
        r"MemoryError|out of memory|cannot allocate memory|oom[- ]?kill|java\.lang\.OutOfMemory",
        OOM,
        "The process ran out of memory.",
        weight=5,
    ),
    Rule(
        "port-in-use",
        r"address already in use|EADDRINUSE|WinError 10048|port \d+ is (already )?in use",
        PORT_IN_USE,
        "The listening port is held by another process.",
        weight=4,
        extra_delay=2.0,
    ),
    Rule(
        "disk-full",
        r"no space left on device|disk (is )?full|ENOSPC",
        DISK_FULL,
        "The filesystem is full.",
        weight=4,
    ),
    Rule(
        "dependency-down",
        r"connection refused|ECONNREFUSED|could not connect|name or service not known"
        r"|no route to host|upstream (is )?(down|unavailable)",
        DEPENDENCY_DOWN,
        "A dependency (database, broker, upstream API) is unreachable.",
        weight=3,
        extra_delay=2.0,
    ),
    Rule(
        "permission",
        r"permission denied|EACCES|access is denied",
        PERMISSION,
        "The process lacks permission for a file, port or device.",
        weight=3,
    ),
    Rule(
        "config-error",
        r"invalid (config|configuration)|config(uration)? (file )?(not found|error)"
        r"|missing required (setting|option|variable)",
        CONFIG_ERROR,
        "The service rejected its configuration.",
        weight=2,
    ),
)


@dataclass
class Diagnosis:
    category: str
    summary: str
    rule: Optional[str] = None
    evidence: list[str] = field(default_factory=list)
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "summary": self.summary,
            "rule": self.rule,
            "evidence": self.evidence,
            "confidence": round(self.confidence, 2),
        }


class RuleEngine:
    """Scores each rule against the log tail and returns the best explanation.

    Selection order: rule weight, then number of matching lines, then definition order
    (custom rules are placed before the built-ins so they win ties).
    """

    def __init__(self, rules: Optional[Iterable[Rule]] = None, tail_lines: int = 100):
        self.rules = list(rules) if rules is not None else list(DEFAULT_RULES)
        self.tail_lines = tail_lines
        self._compiled = [(r, r.regex()) for r in self.rules]

    @classmethod
    def from_config(cls, extra: Iterable[dict[str, Any]] = (), **kwargs: Any) -> RuleEngine:
        custom = []
        for i, raw in enumerate(extra):
            try:
                custom.append(
                    Rule(
                        name=str(raw["name"]),
                        pattern=str(raw["pattern"]),
                        category=str(raw["category"]),
                        description=str(raw.get("description", "")),
                        weight=int(raw.get("weight", 10)),
                        extra_delay=float(raw.get("extra_delay", 0.0)),
                    )
                )
                re.compile(custom[-1].pattern)
            except (KeyError, re.error) as exc:
                raise ValueError(f"rules[{i}] is invalid: {exc!r}") from exc
        return cls(custom + list(DEFAULT_RULES), **kwargs)

    def diagnose(
        self,
        lines: Iterable[str],
        recent_restarts: int = 0,
        crash_loop_threshold: int = 3,
    ) -> Diagnosis:
        tail = [ln for ln in list(lines)[-self.tail_lines :] if ln.strip()]
        best: Optional[tuple[tuple[int, int, int], Rule, list[str]]] = None
        for idx, (rule, rx) in enumerate(self._compiled):
            hits = [ln for ln in tail if rx.search(ln)]
            if not hits:
                continue
            key = (rule.weight, len(hits), -idx)
            if best is None or key > best[0]:
                best = (key, rule, hits)
        if best is not None:
            _, rule, hits = best
            return Diagnosis(
                category=rule.category,
                summary=rule.description or rule.name,
                rule=rule.name,
                evidence=hits[-3:],
                confidence=min(1.0, 0.5 + 0.25 * len(hits)),
            )
        if recent_restarts >= crash_loop_threshold:
            return Diagnosis(
                category=CRASH_LOOP,
                summary=(
                    f"{recent_restarts} restarts in the budget window and no known error pattern "
                    "in the logs: the service is crash-looping."
                ),
                evidence=tail[-3:],
                confidence=0.6,
            )
        return Diagnosis(
            category=UNKNOWN,
            summary="No rule matched the recent log lines.",
            evidence=tail[-3:],
        )

    def extra_delay_for(self, diagnosis: Diagnosis) -> float:
        for rule in self.rules:
            if rule.name == diagnosis.rule:
                return rule.extra_delay
        return 0.0
