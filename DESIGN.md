# Why these decisions?

## Transactional ownership

Selecting a job and changing its owner must happen inside one write transaction. A read followed by an independent update would let workers select the same pending row. `BEGIN IMMEDIATE` reserves SQLite's write lock before selection. The contention test opens separate connections rather than sharing one connection across threads.

## Lease token versus job ID

A job ID identifies work. A lease token identifies one attempt's authority. Every completion, failure, and heartbeat checks status, token, and expiry inside the write transaction. After reassignment, an earlier token cannot complete the job.

## Retry budget

An attempt is consumed at claim time. A worker that dies on every attempt therefore cannot bypass the retry budget. Explicit failures use capped exponential delay; expired leases are immediately eligible after reclamation unless the budget is exhausted. Adding jitter is a useful future extension for larger worker populations.

## External effects

A worker may deliver an email and crash before persisting completion. Retrying could send it twice. Queue fencing alone cannot solve this. Pass the job ID as an idempotency key to an external system that supports it, or use a domain outbox/inbox protocol.

## Next work

Bounded event retention, dead-letter replay with a new dedupe key, operational metrics, cancellation semantics, and a supervised worker loop would extend the current core. Those features are not implemented yet.
