"""Reproducible local benchmark; excludes external work and network I/O."""

import argparse
import concurrent.futures
import json
import os
import platform
import statistics
import tempfile
import time
from pathlib import Path
from lantern import Queue


def drain(path):
    queue = Queue(path)
    completed = 0
    try:
        while True:
            job = queue.claim()
            if job is None:
                return completed
            queue.complete(job, {"total": sum(job.payload["values"])})
            completed += 1
    finally:
        queue.close()


def benchmark(jobs, workers):
    with tempfile.TemporaryDirectory() as directory:
        path = str(Path(directory) / "benchmark.db")
        queue = Queue(path)
        settings = {
            name: queue.db.execute("PRAGMA " + name).fetchone()[0]
            for name in ("journal_mode", "synchronous")
        }
        start = time.perf_counter()
        for i in range(jobs):
            queue.submit("sum", {"values": [i, i + 1]})
        enqueue_seconds = time.perf_counter() - start
        start = time.perf_counter()
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            counts = list(pool.map(drain, [path] * workers))
        process_seconds = time.perf_counter() - start
        latencies = sorted(
            row[0]
            for row in queue.db.execute(
                "SELECT e.at-j.created_at FROM events e JOIN jobs j ON j.id=e.job_id WHERE e.action='completed'"
            )
        )
        summary = {
            "jobs": jobs,
            "workers": workers,
            "completed": sum(counts),
            "worker_counts": counts,
            "enqueue_seconds": round(enqueue_seconds, 4),
            "processing_seconds": round(process_seconds, 4),
            "processed_per_second": round(jobs / process_seconds, 2),
            "end_to_end_latency_ms": {
                "p50": round(statistics.median(latencies) * 1000, 2),
                "p95": round(latencies[int((len(latencies) - 1) * 0.95)] * 1000, 2),
            },
            "environment": {
                "python": platform.python_version(),
                "os": platform.system() + " " + platform.release(),
                "architecture": platform.machine(),
                "logical_cpus": os.cpu_count(),
                "sqlite": __import__("sqlite3").sqlite_version,
            },
            "sqlite_settings": settings,
            "methodology": "enqueue all jobs, then drain with separate processes; processing time includes process startup; no external side effects",
        }
        queue.close()
        if sum(counts) != jobs:
            raise RuntimeError("benchmark did not complete every job")
        return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", type=int, default=1000)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.jobs < 1 or not 1 <= args.workers <= 16:
        parser.error("positive job count and 1–16 workers required")
    result = json.dumps(benchmark(args.jobs, args.workers), indent=2) + "\n"
    if args.output:
        args.output.write_text(result)
    print(result)
