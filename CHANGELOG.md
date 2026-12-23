# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-23

### Added

- `restart.jitter` option (`none`, `full`, `equal`) that randomises exponential backoff delays.
- Per-category remediation `actions`: a command that runs before the restart when the diagnosis
  matches, with a timeout, recorded in the Markdown, JSON and SVG incident reports.
- `watchdog run --reload`: hot config reload that starts added services, stops removed ones
  and restarts a managed process only when its `command`, `cwd` or `env` changed; an invalid
  file is logged and the previous configuration stays active.

## [0.1.0] - 2026-12-09

### Added

- YAML service configuration with validation.
- HTTP, TCP and process health checks, plus a managed process supervisor with log capture.
- Regex rule engine that diagnoses root causes (`oom`, `port-in-use`, `dependency-down`,
  `crash-loop`, `disk-full`, ...) from recent log lines; custom rules take priority.
- Exponential backoff and a sliding-window restart budget that opens a circuit breaker.
- Incident reports as Markdown, JSON and an SVG timeline.
- `watchdog` CLI with `run`, `check` and `report` commands.
- Optional MQTT notifications behind the `mqtt` extra.
- Flaky demo service, demo and production example configs, end-to-end test, and CI on Linux and
  Windows.
