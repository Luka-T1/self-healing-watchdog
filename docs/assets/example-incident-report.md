# Incident flaky-20261208T163027

- **Service:** `flaky`
- **Status:** RESOLVED (service healthy again)
- **Opened:** 2026-12-08T16:30:27.938Z
- **Resolved:** 2026-12-08T16:30:33.116Z
- **Duration:** 5.2s
- **Restarts attempted:** 2

## Suspected cause

**oom** - The process ran out of memory.

Evidence from the logs:

```text
ERROR worker pool exhausted heap: MemoryError: Cannot allocate memory
ERROR worker pool exhausted heap: MemoryError: Cannot allocate memory
```

## Timeline

| t+ (s) | Event | Detail |
|---:|---|---|
| 0.00 | `check_failed` | process exited with code 1 |
| 0.00 | `diagnosed` | oom: The process ran out of memory. |
| 0.00 | `restart_scheduled` | restart #1 in 1.0s (backoff) |
| 1.01 | `restarted` | restart #1 executed |
| 2.04 | `check_failed` | process exited with code 1 |
| 2.04 | `diagnosed` | oom: The process ran out of memory. |
| 2.04 | `restart_scheduled` | restart #2 in 2.0s (backoff) |
| 4.09 | `restarted` | restart #2 executed |
| 5.18 | `recovered` | healthy again (HTTP 200) |

