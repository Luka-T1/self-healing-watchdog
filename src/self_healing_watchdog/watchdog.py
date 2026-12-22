"""The monitoring loop: check, diagnose, remediate with backoff, report."""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from .backoff import ExponentialBackoff, RestartBudget
from .checks import CheckResult, run_check
from .config import Config, ServiceConfig
from .incidents import CIRCUIT_OPEN, OPEN, RESOLVED, Incident, write_incident
from .notify import Notifier
from .rules import Diagnosis, RuleEngine
from .supervisor import ManagedProcess, tail_file

log = logging.getLogger("watchdog")


@dataclass
class ServiceState:
    cfg: ServiceConfig
    backoff: ExponentialBackoff
    budget: RestartBudget
    proc: Optional[ManagedProcess] = None
    incident: Optional[Incident] = None
    failures: int = 0
    attempt: int = 0
    total_restarts: int = 0
    started_at: float = 0.0
    restart_due: Optional[float] = None
    circuit_open: bool = False
    started: bool = False


class Watchdog:
    def __init__(
        self,
        config: Config,
        notifier: Optional[Notifier] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self.notifier = notifier or Notifier()
        self.clock = clock
        self.engine = RuleEngine.from_config(config.rules)
        self.incidents: list[Incident] = []
        self.states = {
            s.name: ServiceState(
                cfg=s,
                backoff=ExponentialBackoff(
                    s.restart.backoff_base,
                    s.restart.backoff_factor,
                    s.restart.backoff_max,
                    jitter=s.restart.jitter,
                ),
                budget=RestartBudget(
                    s.restart.max_restarts, s.restart.window, s.restart.cooldown, clock
                ),
            )
            for s in config.services
        }

    # ------------------------------------------------------------------ events
    def _emit(self, st: ServiceState, kind: str, message: str, **data) -> None:
        level = logging.WARNING if kind in ("check_failed", "circuit_open") else logging.INFO
        log.log(level, "[%s] %s: %s", st.cfg.name, kind, message)
        if st.incident is not None:
            st.incident.add(kind, message, **data)
        self.notifier.notify({"service": st.cfg.name, "kind": kind, "message": message, **data})

    def _persist(self, st: ServiceState) -> None:
        if st.incident is not None:
            write_incident(st.incident, self.config.report_dir)

    # ----------------------------------------------------------------- process
    def _spawn(self, st: ServiceState) -> None:
        if st.cfg.command:
            if st.proc is None:
                st.proc = ManagedProcess(st.cfg)
            pid = st.proc.start(restart_count=st.total_restarts)
            detail = f"pid {pid}"
        else:
            subprocess.run(st.cfg.restart_command or [], check=False, cwd=st.cfg.cwd, timeout=60)
            detail = "restart_command executed"
        st.started_at = self.clock()
        st.started = True
        if st.incident is None:
            log.info("[%s] started (%s)", st.cfg.name, detail)

    def _alive(self, st: ServiceState) -> bool:
        return st.proc.is_alive() if st.proc else True

    def _logs(self, st: ServiceState) -> list[str]:
        if st.proc:
            return st.proc.tail(100)
        return tail_file(st.cfg.log_file, 100) if st.cfg.log_file else []

    # -------------------------------------------------------------------- tick
    def tick(self) -> None:
        for st in self.states.values():
            self._tick_service(st)

    def _tick_service(self, st: ServiceState) -> None:
        now = self.clock()
        cfg = st.cfg
        if not st.started:
            if cfg.command:
                self._spawn(st)
            else:
                st.started, st.started_at = True, now
            return
        if st.restart_due is not None:
            if now >= st.restart_due:
                self._do_restart(st)
            return
        if st.circuit_open:
            if st.budget.allow():  # cooldown elapsed, circuit closed again
                st.circuit_open = False
                self._emit(st, "circuit_closed", "cooldown elapsed, retrying restart")
                st.restart_due = now
            return

        dead = st.proc is not None and not st.proc.is_alive()
        result = (
            CheckResult(False, f"process exited with code {st.proc.exit_code()}")
            if dead and st.proc
            else run_check(cfg.check, lambda: self._alive(st))
        )
        in_grace = (now - st.started_at) < cfg.startup_grace
        if result.ok:
            st.failures = 0
            if st.incident is not None and not in_grace:
                self._resolve(st, result)
            return
        if in_grace and not dead:
            return
        st.failures += 1
        if dead or st.failures >= cfg.failure_threshold:
            self._handle_failure(st, result, now)

    # ----------------------------------------------------------------- failure
    def _handle_failure(self, st: ServiceState, result: CheckResult, now: float) -> None:
        if st.incident is None:
            st.incident = Incident.open(st.cfg.name)
            self.incidents.append(st.incident)
        self._emit(st, "check_failed", result.detail, check=st.cfg.check.type)
        diag = self.engine.diagnose(
            self._logs(st),
            recent_restarts=st.budget.used(),
            crash_loop_threshold=st.cfg.restart.crash_loop_threshold,
        )
        st.incident.diagnoses.append(diag.to_dict())
        self._emit(st, "diagnosed", f"{diag.category}: {diag.summary}", rule=diag.rule)
        st.failures = 0
        if not st.budget.allow():
            st.circuit_open = True
            st.incident.status = CIRCUIT_OPEN
            if st.proc:
                st.proc.stop()
            self._emit(
                st,
                "circuit_open",
                f"restart budget exhausted ({st.cfg.restart.max_restarts} restarts in "
                f"{st.cfg.restart.window:.0f}s); giving up until operator action",
            )
            self._persist(st)
            return
        self._run_action(st, diag)
        delay = st.backoff.delay(st.attempt) + self.engine.extra_delay_for(diag)
        st.attempt += 1
        st.restart_due = now + delay
        self._emit(st, "restart_scheduled", f"restart #{st.attempt} in {delay:.1f}s (backoff)")
        self._persist(st)

    def _run_action(self, st: ServiceState, diag: Diagnosis) -> None:
        """Run the remediation action for the diagnosed category, if one is configured.

        The command runs without a shell and with a timeout. Its outcome is recorded as an
        ``action`` event; a failure never blocks the restart that follows.
        """
        action = st.cfg.actions.get(diag.category)
        if action is None:
            return
        name = " ".join(action.command)
        env = {**os.environ, **st.cfg.env} if st.cfg.env else None
        try:
            proc = subprocess.run(
                action.command,
                cwd=st.cfg.cwd,
                env=env,
                timeout=action.timeout,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            self._emit(
                st,
                "action",
                f"{diag.category} action timed out after {action.timeout:g}s: {name}",
                category=diag.category,
                command=action.command,
                exit_code=None,
                timed_out=True,
            )
            return
        except OSError as exc:
            self._emit(
                st,
                "action",
                f"{diag.category} action could not start: {exc}",
                category=diag.category,
                command=action.command,
                exit_code=None,
                timed_out=False,
                error=str(exc),
            )
            return
        self._emit(
            st,
            "action",
            f"{diag.category} action exited with code {proc.returncode}: {name}",
            category=diag.category,
            command=action.command,
            exit_code=proc.returncode,
            timed_out=False,
        )

    def _do_restart(self, st: ServiceState) -> None:
        st.restart_due = None
        if st.proc:
            st.proc.stop()
        st.budget.record()
        st.total_restarts += 1
        if st.incident is not None:
            st.incident.restarts += 1
        self._spawn(st)
        self._emit(st, "restarted", f"restart #{st.total_restarts} executed")

    def _resolve(self, st: ServiceState, result: CheckResult) -> None:
        inc = st.incident
        assert inc is not None
        inc.status, inc.resolved_at = RESOLVED, time.time()
        self._emit(st, "recovered", f"healthy again ({result.detail})")
        self._persist(st)
        st.incident = None
        st.attempt = 0

    # --------------------------------------------------------------------- run
    def check_once(self) -> dict[str, CheckResult]:
        """One-shot health check of every service (does not start or restart anything)."""
        return {name: run_check(st.cfg.check) for name, st in self.states.items()}

    def run(self, duration: Optional[float] = None, stop: Optional[threading.Event] = None) -> None:
        stop = stop or threading.Event()
        deadline = None if duration is None else self.clock() + duration
        try:
            while not stop.is_set():
                if deadline is not None and self.clock() >= deadline:
                    break
                self.tick()
                stop.wait(self.config.interval)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        for st in self.states.values():
            if st.proc:
                st.proc.stop()
            if st.incident is not None and st.incident.status == OPEN:
                self._persist(st)
        self.notifier.close()
