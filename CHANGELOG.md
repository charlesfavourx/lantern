# Changelog

## 0.2.1

- Refresh the dashboard with grey surfaces, lime/black accents, and an operations sidebar.
- Add current-page search, real queue-health indicators, and a job-details drawer.
- Preserve inspector scroll and keyboard focus during polling; discard stale requests.

## 0.2.0

- Add the operations dashboard, status filters, job inspector, and event timeline.
- Add a JSON API with input bounds, token authentication, and origin/host checks.
- Add worker loops, independent lease renewal, bounded handlers, and graceful signals.
- Add dead-letter replay, worker registry, pagination, and consistent read snapshots.
- Explicitly select FULL synchronous mode with WAL and index recent events/history.
- Package dashboard assets; add Docker and Compose definitions.
- Expand to 22 tests, including subprocess crash recovery and HTTP requests.
- Add a reproducible multi-process benchmark and qualified raw results.

## 0.1.0

- Initial durable queue, fenced leases, retries, priority scheduling, dedupe keys, and CLI.
