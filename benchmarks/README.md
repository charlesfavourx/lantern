# Local benchmark

The checked-in `local-1000.json` is one measured run on an ARM64 macOS host with 8 logical CPUs, Python 3.9.6, and SQLite 3.51.0. SQLite settings are WAL and `synchronous=FULL` (numeric value 2).

- 1,000 jobs enqueued in 0.1331 seconds.
- Four separate processes drained all jobs in 0.7469 seconds, including process startup.
- Drain throughput: 1,338.88 jobs/second.
- Enqueue-to-completion latency: p50 545.09 ms; p95 715.85 ms.

Every job sums two integers and writes a JSON result. All jobs are enqueued before workers start. Latency therefore includes time waiting for the remaining enqueue batch and worker startup. Throughput and percentile values describe different intervals and should not be equated.

This is a synthetic local observation, not a service-level objective or a portable capacity estimate. Filesystem caches, fsync implementation, CPU scheduling, SQLite version, event-index maintenance, and handler cost affect the result. There is no HTTP traffic, network side effect, warmup, repeated-trial confidence interval, or comparison against other queues.

Reproduce from the repository root:

```sh
python -m scripts.benchmark --jobs 1000 --workers 4 --output benchmarks/my-run.json
```

The benchmark uses a temporary database and verifies that every job completed. Increase job counts and run repeated trials on the deployment hardware before making capacity decisions.
