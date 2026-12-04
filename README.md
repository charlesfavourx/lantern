# Lantern

**Background jobs, brought into the light.**

[![Tests](https://github.com/charlesfavourx/lantern/actions/workflows/tests.yml/badge.svg)](https://github.com/charlesfavourx/lantern/actions/workflows/tests.yml)

Lantern is a local-first background-job platform: a durable SQLite queue, supervised worker loops, an operations dashboard, and a JSON API. Follow a job from enqueue to completion, inspect every retry, and replay dead letters without erasing their history.

It explores the hard parts of background processing—ownership, crashes, retries, and visibility—in a small codebase with no third-party runtime dependencies.

## Start the dashboard

Python 3.9+; from the repository root:

```sh
python -m lantern.server --db lantern.db --workers 2
```

Open **http://127.0.0.1:8080**. Create a calculation, text digest, delayed job, or bounded wait. Select **Run recovery example** to watch a real job fail twice, back off, then succeed on attempt three. Inspect a row to see its payload, result, and event timeline.

Optional installation: `python -m pip install .`. HTML, CSS, and JavaScript assets ship inside the Python package.

## What you can operate

- **Interface:** a light grey/lime operations desk, current-page search, keyboard-friendly controls, and a job-details drawer.
- **Live overview:** ready and scheduled work, active jobs, completions, dead letters, and worker heartbeats.
- **Job queue:** status filters, pagination, priority, delayed availability, attempt limits, and dedupe keys.
- **Job inspector:** payload, result, error details, and a durable transition timeline.
- **Recovery controls:** replay a dead job with a fresh attempt budget while retaining its ID and previous events.
- **Worker supervision:** independent lease-renewal threads, bounded built-in handlers, graceful stop signals, and separate worker processes.
- **Access boundary:** loopback by default; non-loopback binding requires an access token. Browser requests enforce same origin; tokens stay in tab memory.

The demo handlers are intentionally bounded and never execute shell commands or fetch arbitrary URLs. The `flaky` handler is a failure simulator, not a real integration.

## Separate API and worker processes

```sh
# Terminal 1
python -m lantern.server --db lantern.db --workers 0

# Terminal 2 (repeat for additional workers)
python -m lantern.worker --db lantern.db --lease 10 --poll 0.5
```

One database file is shared on the **same host**. Each thread or worker owns a separate SQLite connection. Online-worker state is inferred from recent heartbeats, not an OS-level process inventory.

## Docker Compose

```sh
export LANTERN_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build
```

The dashboard and worker use a named data volume and run as a non-root user. The host port is bound to loopback. Enter the environment token through **Access token** in the dashboard. Keep the same environment variable when restarting Compose. Do not commit it.

Scale local workers with `docker compose up --scale worker=3`. Before public deployment, use a TLS reverse proxy and a deliberate authentication, backup, and rate-limit policy. This standard-library server is a reference implementation, not an internet-hardened control plane.

## Queue API

```python
from lantern import Queue, LeaseLost

queue = Queue('jobs.db')
try:
    ident = queue.submit('sum', {'values': [3, 5, 8]}, dedupe_key='calculation:42')
    job = queue.claim(lease_seconds=30)
    if job is not None:
        queue.complete(job, {'total': sum(job.payload['values'])})
    print(queue.inspect(ident))
finally:
    queue.close()
```

Custom handlers can use the queue API; the bundled worker and HTTP API accept only their built-in handler catalog. [HTTP API reference](docs/API.md).

## Architecture

```mermaid
flowchart LR
    UI[Operations dashboard] --> API[JSON API]
    API --> Q[SQLite WAL + FULL sync]
    W[Worker processes] -->|atomic claim| Q
    W --> H[Bounded handler]
    HB[Lease heartbeat thread] --> Q
    H -->|result or retry| Q
    Q --> E[Durable event timeline]
    E --> UI
```

Claims use `BEGIN IMMEDIATE`. A new token fences every attempt: late workers cannot complete reassigned work. Heartbeats extend live leases; the next claimant reclaims expired leases. Queue state and transition events commit together. Dashboard aggregates use read snapshots so counts and pagination do not mix transactions.

**Delivery is at least once.** Lease fencing protects queue ownership, not an external email, payment, or network effect. Make those operations idempotent at their destination.

## Tests and measured performance

```sh
python -m unittest discover -s tests -v
python -m scripts.benchmark --jobs 1000 --workers 4 --output benchmarks/my-run.json
```

The 22 tests include competing claims, a killed subprocess and lease recovery, real heartbeats outliving the original lease, automatic retries, replay restrictions, access controls, and HTTP requests. CI also builds the Docker image, processes a job through its API, restarts the container, and checks that its result survives.

One local 1,000-job run with four processes measured **1,338.88 jobs/second** during the drain phase. That number is a small synthetic workload, includes process startup, excludes external I/O, and is not a production capacity claim. [Raw results and methodology](benchmarks/README.md).

## Boundaries and next steps

Lantern is an early-stage **single-host** platform. SQLite has one writer; use a local filesystem, not a shared network mount. Lease timing assumes a stable host clock. Jobs and event history currently have no retention policy. The dashboard polls rather than streaming events. Embedded workers are convenient for demos; separate worker processes give better operational control. Replay resets attempts on the existing job; an unchanged permanently failing payload can fail again.

There is no multi-host coordinator, tenant isolation, distributed rate limiter, cancellation protocol, cron scheduler, PostgreSQL backend, or exactly-once side-effect guarantee. A PostgreSQL claim backend and an outbox integration would be useful next steps, with new tests for their different concurrency semantics.

[Design decisions](DESIGN.md) · [Operations guide](docs/OPERATIONS.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · MIT
