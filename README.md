# self-healing-watchdog

A cross-platform service watchdog for industrial and edge setups that health-checks your services, diagnoses failures from their logs, heals them with backoff and a restart budget, and writes an incident report.

[![CI](https://github.com/Luka-T1/self-healing-watchdog/actions/workflows/ci.yml/badge.svg)](https://github.com/Luka-T1/self-healing-watchdog/actions/workflows/ci.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Version 0.2.0](https://img.shields.io/badge/version-0.2.0-informational)

## Demo

The demo service crashes on its first two starts with an out-of-memory error and is healthy from the third. The watchdog notices, diagnoses, waits 1 s, then 2 s, and brings it back (about 7 seconds end to end):

```text
$ watchdog run examples/demo.yaml --duration 30
17:30:26 [flaky] started (pid 107796)
17:30:27 [flaky] check_failed: process exited with code 1
17:30:27 [flaky] diagnosed: oom: The process ran out of memory.
17:30:27 [flaky] restart_scheduled: restart #1 in 1.0s (backoff)
17:30:28 [flaky] restarted: restart #1 executed
17:30:29 [flaky] check_failed: process exited with code 1
17:30:29 [flaky] diagnosed: oom: The process ran out of memory.
17:30:29 [flaky] restart_scheduled: restart #2 in 2.0s (backoff)
17:30:32 [flaky] restarted: restart #2 executed
17:30:33 [flaky] recovered: healthy again (HTTP 200)
```

![Incident timeline generated from the demo run](docs/assets/incident-timeline.svg)

## Why this is interesting

- **Diagnosis, not just restarts.** Most supervisors blindly restart. This one reads the recent log lines and names a root-cause category (`oom`, `port-in-use`, `dependency-down`, `crash-loop`, `disk-full`, ...) so the incident report tells you *why*.
- **Pluggable rules.** Diagnosis is a small regex rule engine. Add site-specific rules (a PLC timeout, a field-bus error) in YAML; they take priority over the built-ins.
- **Safe remediation.** Exponential backoff spaces restarts out, and a sliding-window restart budget works as a circuit breaker: a service that keeps dying is left alone and flagged instead of being restarted forever.
- **Edge friendly.** Pure Python, one runtime dependency (PyYAML), works on Windows and Linux, no daemon or database. Managed processes get their logs captured; external services (systemd and friends) are checked and healed through a `restart_command`.
- **Auditable.** Every incident becomes a Markdown report, a JSON document and an SVG timeline.

## Quick start

```bash
pip install -e .                                   # add ".[mqtt]" for MQTT notifications
watchdog run examples/demo.yaml --duration 30      # watch it heal the flaky service
watchdog report reports --svg timeline.svg         # Markdown report + SVG timeline
```

Add `--reload` to `watchdog run` to apply config edits without stopping the watchdog (see [Hot config reload](#hot-config-reload)). Other commands: `watchdog check config.yaml` (one-shot health check, exit code 1 if anything is down) and `watchdog report reports --format json`. A fully annotated config lives in [`examples/production.yaml`](examples/production.yaml).

Minimal config:

```yaml
interval: 5
services:
  - name: api
    command: "{python} -m myapp --port 8080"    # managed: started, logged, restarted
    check: {type: http, url: http://127.0.0.1:8080/health}
    restart: {backoff_base: 1, backoff_max: 60, max_restarts: 5, window: 300}
```

## How it works

```mermaid
flowchart LR
    C[config.yaml] --> L{{check loop<br/>http / tcp / process}}
    L -- healthy --> L
    L -- failed --> D[rule engine<br/>log tail to category]
    D --> B{restart budget<br/>left?}
    B -- yes --> R[exponential backoff<br/>then restart]
    R --> L
    B -- no --> X[circuit open<br/>stop restarting]
    D --> I[(incident<br/>timeline)]
    R --> I
    X --> I
    I --> O[Markdown + JSON + SVG report]
    I -.-> M[optional MQTT event]
```

1. Each service is checked every `interval` seconds (HTTP URL, TCP port, or liveness of the managed process). A dead process is detected immediately; other failures need `failure_threshold` consecutive misses, and a `startup_grace` period after each restart is ignored.
2. On failure an incident is opened and the last 100 log lines go through the rule engine. Highest rule weight wins, then the number of matching lines. If nothing matches but the service has restarted `crash_loop_threshold` times inside the window, the cause is `crash-loop`.
3. If the service maps the diagnosed category to a command under `actions`, that command runs first, without a shell and with a timeout (default 30 s). Its exit code, or the timeout, is recorded as an `action` event in the incident timeline; a failed action never blocks the restart.
4. A restart is scheduled after `backoff_base * factor^attempt` seconds (capped, plus a per-rule extra delay for causes like `port-in-use`). Set `restart.jitter` to `full` (uniform in `[0, delay]`) or `equal` (`delay/2` plus uniform in `[0, delay/2]`) so that services which failed together do not all restart at the same moment; the default `none` keeps the delays deterministic, and the per-rule extra delay is always added without jitter. Each restart spends one unit of the budget (`max_restarts` per `window`).
5. When the budget is gone the circuit opens: the watchdog stops restarting, marks the incident `circuit_open` and writes the report. An optional `cooldown` closes the circuit again automatically.
6. When the service is healthy again the incident is resolved and its report written to `report_dir`.

Custom rule example:

```yaml
rules:
  - {name: modbus-timeout, pattern: "modbus.*(timeout|no response)", category: field-bus-offline, extra_delay: 5}
```

Per-category remediation actions (a plain string, a list, or a mapping with `command` and `timeout`):

```yaml
services:
  - name: opc-gateway
    command: ["/opt/gateway/bin/gateway"]
    check: {type: tcp, port: 4840}
    actions:
      port-in-use: ["fuser", "-k", "4840/tcp"]
      disk-full: {command: ["/opt/gateway/bin/cleanup", "--logs"], timeout: 60}
```

### Hot config reload

`watchdog run config.yaml --reload` polls the modification time of the config file (the same on Windows and Linux) and applies a change between two checks:

- added services start on the next tick, removed services are stopped and an open incident is written with a `service_removed` event;
- a managed process is restarted only if its own `command`, `cwd` or `env` changed; every other service keeps its process and PID;
- services that stay keep their open incident and the restarts already counted in their budget, while new thresholds, checks, `restart` limits and `actions` apply from the next tick;
- changed `rules`, `interval` and `report_dir` take effect immediately; `mqtt` settings need a restart of the watchdog;
- if the new file is invalid (YAML or validation error, or a broken rule), the error is logged and the watchdog keeps running with the previous configuration until the file is fixed.

## Results / example report

Real output of the demo run above ([full file](docs/assets/example-incident-report.md)):

```text
Incident flaky-20261208T163027  |  RESOLVED  |  duration 5.2s  |  2 restarts
Suspected cause: oom - The process ran out of memory.
  evidence: ERROR worker pool exhausted heap: MemoryError: Cannot allocate memory

t+0.00  check_failed        process exited with code 1
t+0.00  diagnosed           oom: The process ran out of memory.
t+0.00  restart_scheduled   restart #1 in 1.0s (backoff)
t+1.01  restarted           restart #1 executed
t+2.04  check_failed        process exited with code 1
t+2.04  restart_scheduled   restart #2 in 2.0s (backoff)
t+4.09  restarted           restart #2 executed
t+5.18  recovered           healthy again (HTTP 200)
```

The test suite (rules, backoff, restart budget, reports, CLI, MQTT payloads and an end-to-end heal of the demo service) runs with `pip install -e ".[dev]" && pytest`.

## References

- Michael Nygard, *Release It!*: the circuit breaker and bulkhead stability patterns.
- [AWS Architecture Blog: Exponential Backoff and Jitter](https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/)
- [Erlang/OTP supervisor restart intensity](https://www.erlang.org/doc/design_principles/sup_princ) (max restarts per time window, the model behind the restart budget)
- [systemd `Restart=`, `StartLimitBurst=` and `StartLimitIntervalSec=`](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)
- [MQTT 3.1.1 specification](https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/mqtt-v3.1.1.html)

## Future ideas

- Dependency graph between services (do not restart A while its dependency B is down).
- Escalating remediation actions per category (clear a lock file, free a port, reboot a device).
- Prometheus metrics endpoint and a small web view over the incident store.
- Rotating log tail for external services via journald and the Windows Event Log.
- Learned rules: suggest new regex rules from recurring `unknown` incidents.

## Roadmap / Releases

| Version | Status | Scope |
|---|---|---|
| v0.1.0 | released | HTTP/TCP/process checks, regex rule engine, exponential backoff, restart budget with circuit breaker, Markdown/JSON/SVG incident reports, `run`/`check`/`report` CLI, optional MQTT hook, flaky-service demo |
| **v0.2.0** | released | Backoff jitter, per-category remediation actions, hot config reload |
| v0.3.0 | planned | Service dependencies, Prometheus metrics, systemd and Windows service packaging |

## License

MIT, see [LICENSE](LICENSE).
