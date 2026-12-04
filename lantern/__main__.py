import argparse
import json
import tempfile
from pathlib import Path
from .queue import Queue


def main():
    p = argparse.ArgumentParser(description="Lantern: durable local job queue")
    p.add_argument("--db", default="lantern.db")
    sub = p.add_subparsers(dest="command", required=True)
    submit = sub.add_parser("submit")
    submit.add_argument("kind")
    submit.add_argument("payload", help="JSON payload")
    submit.add_argument("--dedupe-key")
    sub.add_parser("stats")
    inspect = sub.add_parser("inspect")
    inspect.add_argument("id")
    sub.add_parser("demo")
    args = p.parse_args()
    if args.command == "demo":
        with tempfile.TemporaryDirectory() as directory:
            q = Queue(Path(directory) / "demo.db")
            try:
                ident = q.submit("sum", {"values": [3, 5, 8]}, dedupe_key="example")
                job = q.claim()
                q.complete(job, sum(job.payload["values"]))
                print(
                    json.dumps(
                        {"job": q.inspect(ident), "history": q.history(ident)}, indent=2
                    )
                )
            finally:
                q.close()
        return
    q = Queue(args.db)
    try:
        if args.command == "submit":
            result = q.submit(
                args.kind, json.loads(args.payload), dedupe_key=args.dedupe_key
            )
        elif args.command == "stats":
            result = q.stats()
        else:
            result = q.inspect(args.id)
        print(json.dumps(result, indent=2))
    finally:
        q.close()


if __name__ == "__main__":
    main()
