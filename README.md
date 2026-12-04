# Lantern

**Keep background work alive when workers disappear.**

Lantern is a local, durable job queue built on SQLite. Workers claim time-limited leases, renew them while working, and complete jobs with a unique lease token. If a worker crashes, the next claimant reclaims expired work. A stale worker cannot acknowledge a job assigned to someone else.

A compact systems project for exploring at-least-once delivery, retry policy, database contention, and worker failure. No broker or runtime dependencies are required.

## Try it

Python 3.9+; run from the repository root:

```sh
python -m lantern demo
python -m lantern --db jobs.db submit thumbnail '{"image":"example.png"}' --dedupe-key image:42
python -m lantern --db jobs.db stats
python -m unittest discover -s tests -v
```

The demo uses a temporary database and prints a completed job plus its event history. Optional installation: `python -m pip install .` adds the `lantern` command.

## Worker API

```python
from lantern import Queue, LeaseLost

queue = Queue('jobs.db')
try:
    job = queue.claim(lease_seconds=30, kind='thumbnail')
    if job is not None:
        try:
            # Perform your idempotent operation here.
            queue.heartbeat(job, lease_seconds=30)
            queue.complete(job, {'output': 'thumbnail.png'})
        except LeaseLost:
            pass  # Another worker may now own this job.
        except Exception as exc:
            queue.fail(job, exc, retry_base=2, retry_cap=60)
finally:
    queue.close()
```

Create one `Queue` per worker/thread. The CLI submits and inspects work; application code supplies handlers through the API.

## What it handles

| Mechanism | Behavior |
| --- | --- |
| Atomic claim | `BEGIN IMMEDIATE` serializes selection and ownership changes |
| Lease fencing | Every claim receives a new token; late completion is rejected |
| Heartbeats | Extend a live lease; expired leases cannot be renewed |
| Retries | Capped exponential delay, with a maximum attempt count |
| Dead letters | Exhausted retries and exhausted expired leases become `dead` |
| Idempotent enqueue | A dedupe key returns the existing job ID, including terminal jobs |
| Scheduling | Priority among available jobs, optional delayed availability |
| History | State-transition events committed in the same transaction |

```mermaid
stateDiagram-v2
    [*] --> pending: submit
    pending --> running: atomic claim + lease
    running --> done: complete with live token
    running --> pending: retry or expired lease
    running --> dead: attempt limit reached
```

## Engineering notes

SQLite WAL permits readers alongside a writer, while claim/fail/complete operations use short write transactions. Time is injectable for deterministic failure tests. JSON serialization rejects NaN and happens before state changes where possible. Nine tests cover contention, persistence, lease expiry, retry exhaustion, deduplication, scheduling, and heartbeat behavior.

## Boundaries

Lantern provides **at-least-once execution**, not exactly-once external effects. Fencing protects queue state; handlers must make their own external operations idempotent. Use a local filesystem, not a network-mounted SQLite file. Expiry uses wall-clock time and assumes a reasonably stable host clock. Expired leases are reclaimed when a worker calls `claim`; there is no background reaper. Dedupe keys are retained indefinitely. There is no built-in cancellation, distributed consensus, retention policy, or worker supervisor. This is an early-stage implementation, not a managed queue service.

[Design decisions](DESIGN.md) · [Contributing](CONTRIBUTING.md) · MIT
