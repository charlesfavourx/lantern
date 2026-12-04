"""Supervised worker loop with independent lease renewal and bounded demo handlers."""

import argparse
import hashlib
import json
import math
import os
import signal
import threading
import time
import uuid
from .queue import Queue, LeaseLost

HANDLERS = {
    "sum": "Add a list of numbers",
    "digest": "SHA-256 a text payload",
    "flaky": "Fail the first N attempts to demonstrate retries",
    "wait": "Simulate a bounded long-running job",
}


def validate_payload(kind, payload):
    if kind not in HANDLERS or not isinstance(payload, dict):
        raise ValueError("expected a supported job kind and an object payload")
    if kind == "sum":
        values = payload.get("values")
        if (
            not isinstance(values, list)
            or len(values) > 10000
            or any(
                type(x) not in (int, float) or not math.isfinite(x) or abs(x) > 1e100
                for x in values
            )
        ):
            raise ValueError(
                "sum requires up to 10000 finite numbers with magnitude <= 1e100"
            )
    elif kind == "digest":
        if not isinstance(payload.get("text"), str) or len(payload["text"]) > 16000:
            raise ValueError("digest requires text up to 16000 characters")
    elif kind == "flaky":
        count = payload.get("failures", 2)
        if type(count) is not int or not 0 <= count <= 20:
            raise ValueError("failures must be an integer between 0 and 20")
    elif kind == "wait":
        seconds = payload.get("seconds", 5)
        if (
            type(seconds) not in (int, float)
            or not math.isfinite(seconds)
            or not 0 <= seconds <= 60
        ):
            raise ValueError("wait requires seconds between 0 and 60")


def execute(job, stop):
    validate_payload(job.kind, job.payload)
    if job.kind == "sum":
        return {
            "total": sum(job.payload["values"]),
            "items": len(job.payload["values"]),
        }
    if job.kind == "digest":
        text = job.payload["text"].encode("utf-8")
        return {"sha256": hashlib.sha256(text).hexdigest(), "bytes": len(text)}
    if job.kind == "flaky":
        if job.attempt <= job.payload.get("failures", 2):
            raise RuntimeError(
                "demonstration transient failure on attempt " + str(job.attempt)
            )
        return {"recovered": True, "attempt": job.attempt}
    if stop.wait(job.payload.get("seconds", 5)):
        raise InterruptedError("worker stopped during job")
    return {"waited_seconds": job.payload.get("seconds", 5)}


def run_one(path, queue, job, worker_id, stop, *, lease_seconds=10, retry_base=1):
    finished = threading.Event()
    lost = threading.Event()

    def renew():
        heartbeat_queue = Queue(path)
        try:
            while not finished.wait(min(lease_seconds / 3, 5)):
                try:
                    heartbeat_queue.heartbeat(job, lease_seconds=lease_seconds)
                    heartbeat_queue.worker_status(
                        worker_id, state="running", job_id=job.id
                    )
                except Exception:
                    lost.set()
                    return
        finally:
            heartbeat_queue.close()

    queue.worker_status(worker_id, state="running", job_id=job.id)
    thread = threading.Thread(target=renew, daemon=True)
    thread.start()
    success = False
    try:
        result = execute(job, stop)
        if lost.is_set():
            raise LeaseLost("heartbeat failed; abandon completion")
        queue.complete(job, result)
        success = True
    except LeaseLost:
        pass
    except Exception as exc:
        try:
            queue.fail(job, exc, retry_base=retry_base)
        except LeaseLost:
            pass
    finally:
        finished.set()
        thread.join()
        queue.worker_status(worker_id, completed=int(success), failed=int(not success))
    return success


def run_worker(path, *, stop=None, worker_id=None, lease_seconds=10, poll_seconds=0.5):
    if lease_seconds <= 0 or poll_seconds <= 0:
        raise ValueError("lease and polling intervals must be positive")
    stop = stop or threading.Event()
    worker_id = worker_id or f"worker-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    queue = Queue(path)
    try:
        while not stop.is_set():
            queue.worker_status(worker_id)
            job = queue.claim(lease_seconds=lease_seconds)
            if job is None:
                stop.wait(poll_seconds)
            else:
                run_one(path, queue, job, worker_id, stop, lease_seconds=lease_seconds)
    finally:
        queue.worker_status(worker_id, state="stopped")
        queue.close()


def main():
    parser = argparse.ArgumentParser(description="Run a Lantern worker")
    parser.add_argument("--db", default="lantern.db")
    parser.add_argument("--lease", type=float, default=10)
    parser.add_argument("--poll", type=float, default=0.5)
    args = parser.parse_args()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    run_worker(args.db, stop=stop, lease_seconds=args.lease, poll_seconds=args.poll)


if __name__ == "__main__":
    main()
