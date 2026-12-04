"""Local-first operations dashboard and JSON API."""

import argparse
import hmac
import json
import os
import re
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import parse_qs, urlsplit
from .queue import Queue
from .worker import HANDLERS, run_worker, validate_payload

MAX_BODY = 65536
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}


def make_server(path, *, host="127.0.0.1", port=8080, token=None):
    if host not in {"127.0.0.1", "localhost", "0.0.0.0"}:
        raise ValueError("unsupported bind address")
    if host == "0.0.0.0" and (not isinstance(token, str) or len(token) < 24):
        raise ValueError(
            "non-loopback binding requires LANTERN_TOKEN with at least 24 characters"
        )
    q = Queue(path)
    q.close()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, payload, content_type="application/json"):
            data = (
                payload
                if isinstance(payload, bytes)
                else json.dumps(payload, allow_nan=False).encode()
            )
            self.send_response(status)
            for key, value in {
                "Content-Type": content_type + "; charset=utf-8",
                "Content-Length": str(len(data)),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'",
                "Referrer-Policy": "no-referrer",
            }.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def authorized(self):
            # Reject cross-origin browser writes and DNS-rebinding in local mode.
            host_header = self.headers.get("Host", "")
            if not token:
                try:
                    hostname = urlsplit("http://" + host_header).hostname
                except ValueError:
                    hostname = None
                if hostname not in {"127.0.0.1", "localhost"}:
                    self.reply(403, {"error": "local host required"})
                    return False
            origin = self.headers.get("Origin")
            if origin:
                parsed = urlsplit(origin)
                if (
                    parsed.scheme not in ("http", "https")
                    or parsed.netloc != host_header
                ):
                    self.reply(403, {"error": "same-origin requests required"})
                    return False
            if token and not hmac.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + token
            ):
                self.reply(401, {"error": "a valid access token is required"})
                return False
            return True

        def body(self):
            if self.headers.get("Transfer-Encoding"):
                raise ValueError("chunked requests are not supported")
            if self.headers.get_content_type() != "application/json":
                raise ValueError("expected application/json")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise ValueError("JSON body must be 1–65536 bytes")
            self.connection.settimeout(5)

            def invalid_constant(value):
                raise ValueError("non-finite JSON number: " + value)

            data = json.loads(self.rfile.read(size), parse_constant=invalid_constant)
            if not isinstance(data, dict):
                raise ValueError("body must be an object")
            return data

        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path in ASSETS:
                name, mime = ASSETS[parsed.path]
                return self.reply(
                    200, files("lantern").joinpath("static", name).read_bytes(), mime
                )
            if parsed.path == "/health":
                return self.reply(200, {"status": "ok", "service": "lantern"})
            if not self.authorized():
                return
            queue = Queue(path)
            try:
                if parsed.path == "/api/overview":
                    return self.reply(200, queue.overview())
                if parsed.path == "/api/handlers":
                    return self.reply(200, HANDLERS)
                if parsed.path == "/api/jobs":
                    query = parse_qs(parsed.query)
                    return self.reply(
                        200,
                        queue.list_jobs(
                            status=query.get("status", [None])[0],
                            limit=int(query.get("limit", [25])[0]),
                            offset=int(query.get("offset", [0])[0]),
                        ),
                    )
                match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})", parsed.path)
                if match:
                    job = queue.inspect(match[1])
                    job["events"] = queue.history(match[1])
                    return self.reply(200, job)
                self.reply(404, {"error": "not found"})
            except KeyError:
                self.reply(404, {"error": "job not found"})
            except (ValueError, TypeError):
                self.reply(400, {"error": "invalid query parameters"})
            except sqlite3.OperationalError:
                self.reply(503, {"error": "database busy; retry later"})
            finally:
                queue.close()

        def do_POST(self):
            if not self.authorized():
                return
            queue = Queue(path)
            try:
                parsed = urlsplit(self.path)
                if parsed.path == "/api/jobs":
                    data = self.body()
                    kind = data.get("kind")
                    payload = data.get("payload")
                    validate_payload(kind, payload)
                    priority, attempts, delay = (
                        data.get("priority", 0),
                        data.get("max_attempts", 3),
                        data.get("delay", 0),
                    )
                    if type(priority) is not int or not -100 <= priority <= 100:
                        raise ValueError("priority must be an integer from -100 to 100")
                    if type(attempts) is not int or not 1 <= attempts <= 20:
                        raise ValueError("max_attempts must be an integer from 1 to 20")
                    if type(delay) not in (int, float) or not 0 <= delay <= 86400:
                        raise ValueError("delay must be between 0 and 86400 seconds")
                    key = data.get("dedupe_key")
                    if key is not None and (
                        not isinstance(key, str) or not 1 <= len(key) <= 200
                    ):
                        raise ValueError("dedupe_key must contain 1–200 characters")
                    ident = queue.submit(
                        kind,
                        payload,
                        priority=priority,
                        delay=delay,
                        max_attempts=attempts,
                        dedupe_key=key,
                    )
                    return self.reply(201, {"id": ident})
                match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})/replay", parsed.path)
                if match:
                    self.body()
                    queue.replay(match[1])
                    return self.reply(200, {"id": match[1], "status": "pending"})
                self.reply(404, {"error": "not found"})
            except KeyError:
                self.reply(404, {"error": "job not found"})
            except (ValueError, TypeError, TimeoutError) as exc:
                self.reply(400, {"error": str(exc)[:200]})
            except sqlite3.OperationalError:
                self.reply(503, {"error": "database busy; retry later"})
            finally:
                queue.close()

    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(description="Run the Lantern operations dashboard")
    parser.add_argument("--db", default="lantern.db")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--workers",
        type=int,
        default=2,
        help="embedded demo workers; 0 for separate worker processes",
    )
    args = parser.parse_args()
    if not 0 <= args.workers <= 16:
        parser.error("--workers must be between 0 and 16")
    server = make_server(
        args.db, host=args.host, port=args.port, token=os.environ.get("LANTERN_TOKEN")
    )
    stop = threading.Event()
    threads = [
        threading.Thread(
            target=run_worker, args=(args.db,), kwargs={"stop": stop}, daemon=True
        )
        for _ in range(args.workers)
    ]
    for thread in threads:
        thread.start()
    print(f"Lantern dashboard: http://{args.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        for thread in threads:
            thread.join(timeout=12)


if __name__ == "__main__":
    main()
