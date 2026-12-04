# Operating the reference platform

## Data ownership

The database, WAL, and shared-memory files belong on the same host. Do not copy the live `.db` file alone as a backup. Use SQLite's backup API while the service runs, or stop all connections before copying its complete state. Store backups separately and exercise restore procedures.

The application explicitly selects WAL and `synchronous=FULL`. This improves transaction durability; it does not replace a trustworthy filesystem, working hardware, or backups.

## Worker loss

To observe a real crash locally:

1. Start the dashboard with `--workers 0`.
2. Start a separate `python -m lantern.worker --db lantern.db --lease 10` process.
3. Submit a `wait` job with 30 seconds and inspect its running state.
4. Kill that worker process, then start another worker.
5. After lease expiry, the replacement can reclaim the job. Its timeline shows `lease expired` and a second claim.

A graceful interrupt instead asks the handler to stop and schedules a failure/retry when its lease is still valid. This differs from an abrupt process death. The automated crash test kills a subprocess and checks actual lease recovery.

## Attempts and dead letters

An attempt is consumed when claimed. Both explicit failures and repeated worker crashes exhaust the budget. Dead letters require an explicit replay action. Replay retains identity, dedupe key, and all earlier events; it resets the attempt counter. Investigate a permanent error before replaying unchanged work.

## Access and hosting

Local mode binds to loopback and checks the browser origin and local Host header. To bind `0.0.0.0`, set a random `LANTERN_TOKEN` of at least 24 characters. Tokens are shared administrative credentials, not per-user accounts. The dashboard keeps a token only in memory; refreshing clears it.

For public hosting, place TLS and request limits in front of the service, restrict network access, and manage credentials through a secret store. Keep the SQLite disk persistent. Prefer a single host with separate API and worker processes. The current design does not support sharing SQLite between independent hosts.

The `/health` endpoint confirms the HTTP process is serving. It does not establish that workers are keeping up. Inspect ready age, dead-letter counts, and heartbeat recency separately. Worker counts show only the latest 20 registered records; old worker records are not pruned automatically.

## Container validation

CI builds the image, runs an authenticated server with an embedded worker, checks a job result, restarts the same container, and verifies the result persists. This covers the image and its volume path. Compose scaling, public TLS, cloud volumes, and production failure handling require separate environment-specific checks.
