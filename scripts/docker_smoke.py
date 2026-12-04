"""Exercise the packaged HTTP app and optionally verify state after restart."""

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path


def request(base, path, payload=None):
    headers = {"Authorization": "Bearer " + os.environ["LANTERN_TOKEN"]}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=3) as response:
        return json.load(response)


def wait_until(action, predicate, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = action()
            if predicate(result):
                return result
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(0.25)
    raise RuntimeError("smoke test timed out")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--verify-restart", action="store_true")
    args = parser.parse_args()
    wait_until(
        lambda: request(args.url, "/health"), lambda result: result["status"] == "ok"
    )
    if args.verify_restart:
        ident = args.checkpoint.read_text().strip()
        result = request(args.url, "/api/jobs/" + ident)
        assert result["status"] == "done" and result["result"]["total"] == 16
        print("Container restart preserved the completed job and its result.")
    else:
        result = request(
            args.url, "/api/jobs", {"kind": "sum", "payload": {"values": [3, 5, 8]}}
        )
        ident = result["id"]
        result = wait_until(
            lambda: request(args.url, "/api/jobs/" + ident),
            lambda result: result["status"] == "done",
        )
        assert result["result"]["total"] == 16
        args.checkpoint.write_text(ident)
        print("Installed container API and worker completed a job successfully.")
