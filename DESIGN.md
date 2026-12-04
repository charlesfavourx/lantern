# Why these decisions?

## Transactional ownership

Selecting a job and changing its owner must happen inside one write transaction. A read followed by an independent update would let workers select the same pending row. `BEGIN IMMEDIATE` reserves SQLite's write lock before selection. The contention test opens separate connections rather than sharing one connection across threads.

## Lease token versus job ID

A job ID identifies work. A lease token identifies one attempt's authority. Every completion, failure, and heartbeat checks status, token, and expiry inside the write transaction. After reassignment, an earlier token cannot complete the job.

## Retry budget

An attempt is consumed at claim time. A worker that dies on every attempt therefore cannot bypass the retry budget. Explicit failures use capped exponential delay; expired leases are immediately eligible after reclamation unless the budget is exhausted. Adding jitter is a useful future extension for larger worker populations.

## External effects

A worker may deliver an email and crash before persisting completion. Retrying could send it twice. Queue fencing alone cannot solve this. Pass the job ID as an idempotency key to an external system that supports it, or use a domain outbox/inbox protocol.

## Operations surface

The dashboard reads JSON endpoints, polls every 2.5 seconds, and renders escaped job data. API reads use per-request connections; queue counts and pagination use SQLite read snapshots. The workers table is an observational registry, not an ownership authority. Only live job lease tokens authorize completion.

The worker renews leases on a separate connection and thread. A heartbeat failure abandons completion authority. Custom external handlers must still make side effects idempotent; stopping or losing a lease cannot undo already performed effects.

## Replay semantics

Replay is an operator action permitted only for dead jobs. It preserves the job ID, dedupe key, and prior history, resets attempts, and schedules immediately. This is deliberately distinct from submitting different logical work with a new dedupe key.

## Durability and deployment

Every connection explicitly selects WAL and FULL synchronous mode. The containers share one local persistent volume on one host. A multi-host deployment would need a different storage/coordination backend rather than placing this SQLite file on a network mount.

## Next work

Bounded retention, cancellation semantics, PostgreSQL claims, an outbox integration, and versioned handler registration remain future work. The standard-library HTTP adapter is intended for local demos and controlled environments, not hostile public traffic.

## Interface direction

The operations desk uses grey surfaces, lime and black accents, a compact navigation rail, and a contextual job drawer. Its visual reference is HorizonX’s [NexusFlow Dashboard](https://horizonx.so/explore/nexusflow-dashboard). The layout is adapted to queue operations: real queue-state distribution, ready-job age, worker heartbeats, and attempt history. Search is explicitly scoped to the current page.
