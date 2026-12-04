import http.client
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from lantern import Queue, LeaseLost
from lantern.server import make_server
from lantern.worker import run_one, validate_payload


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "jobs.db"
        self.queue = Queue(self.path)

    def tearDown(self):
        self.queue.close()
        self.tmp.cleanup()

    def test_replay_only_dead_jobs_and_preserve_history(self):
        ident = self.queue.submit("flaky", {"failures": 1}, max_attempts=1)
        with self.assertRaises(ValueError):
            self.queue.replay(ident)
        self.queue.fail(self.queue.claim(), "failed")
        self.queue.replay(ident)
        self.assertEqual(self.queue.inspect(ident)["attempts"], 0)
        self.assertEqual(self.queue.inspect(ident)["status"], "pending")
        self.assertIn("dead", [e["action"] for e in self.queue.history(ident)])
        self.assertEqual(self.queue.history(ident)[-1]["action"], "replayed")

    def test_pagination_and_filter(self):
        for i in range(7):
            self.queue.submit("sum", {"values": [i]})
        self.queue.complete(self.queue.claim(), 1)
        page = self.queue.list_jobs(status="pending", limit=2, offset=2)
        self.assertEqual(page["total"], 6)
        self.assertEqual(len(page["items"]), 2)
        self.assertNotIn("token", page["items"][0])
        with self.assertRaises(ValueError):
            self.queue.list_jobs(limit=-1)

    def test_worker_handler_and_metrics(self):
        ident = self.queue.submit("sum", {"values": [2, 3]})
        job = self.queue.claim()
        self.assertTrue(
            run_one(self.path, self.queue, job, "test-worker", threading.Event())
        )
        self.assertEqual(self.queue.inspect(ident)["result"]["total"], 5)
        overview = self.queue.overview()
        self.assertEqual(overview["completed_last_minute"], 1)
        self.assertEqual(overview["workers"][0]["completed"], 1)

    def test_real_worker_heartbeat_outlives_original_lease(self):
        ident = self.queue.submit("wait", {"seconds": 1.8})
        job = self.queue.claim(lease_seconds=1.2)
        self.assertTrue(
            run_one(
                self.path,
                self.queue,
                job,
                "heartbeat-worker",
                threading.Event(),
                lease_seconds=1.2,
            )
        )
        self.assertEqual(self.queue.inspect(ident)["status"], "done")

    def test_process_crash_and_recovery(self):
        ident = self.queue.submit("sum", {"values": [1, 2]})
        source = "from lantern import Queue;import sys,time,json;q=Queue(sys.argv[1]);j=q.claim(lease_seconds=.3);print(j.id,flush=True);time.sleep(60)"
        process = subprocess.Popen(
            [sys.executable, "-c", source, str(self.path)],
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertEqual(process.stdout.readline().strip(), ident)
            process.kill()
            process.wait(timeout=5)
            time.sleep(0.35)
            recovered = self.queue.claim()
            self.assertEqual(recovered.id, ident)
            self.assertEqual(recovered.attempt, 2)
            self.queue.complete(recovered)
            self.assertIn(
                "lease_expired", [e["action"] for e in self.queue.history(ident)]
            )
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()

    def test_flaky_handler_retries_then_succeeds(self):
        ident = self.queue.submit("flaky", {"failures": 2})
        for _ in range(3):
            run_one(
                self.path,
                self.queue,
                self.queue.claim(),
                "w",
                threading.Event(),
                retry_base=0,
            )
        job = self.queue.inspect(ident)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["attempt"], 3)

    def test_invalid_payload(self):
        for kind, payload in [
            ("shell", {}),
            ("sum", {"values": [True]}),
            ("wait", {"seconds": float("inf")}),
            ("flaky", {"failures": -1}),
        ]:
            with self.assertRaises(ValueError):
                validate_payload(kind, payload)


class APITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "api.db"
        self.server = make_server(self.path, port=0, token="test-token")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=3
        )

    def tearDown(self):
        self.connection.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def request(self, method, path, data=None, *, auth=True, extra=None):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer test-token"
        headers.update(extra or {})
        self.connection.request(
            method, path, json.dumps(data) if data is not None else None, headers
        )
        response = self.connection.getresponse()
        raw = response.read()
        return response.status, (
            json.loads(raw)
            if "application/json" in response.getheader("Content-Type")
            else raw
        )

    def test_authenticated_submit_inspect_and_history(self):
        status, data = self.request(
            "POST", "/api/jobs", {"kind": "sum", "payload": {"values": [1, 2]}}
        )
        self.assertEqual(status, 201)
        status, data = self.request("GET", "/api/jobs/" + data["id"])
        self.assertEqual(status, 200)
        self.assertEqual(data["events"][0]["action"], "submitted")
        self.assertNotIn("token", data)

    def test_auth_and_origin_guards(self):
        self.assertEqual(self.request("GET", "/api/jobs", auth=False)[0], 401)
        self.assertEqual(
            self.request(
                "POST", "/api/jobs", {}, extra={"Origin": "https://foreign.example"}
            )[0],
            403,
        )

    def test_invalid_body_and_pagination(self):
        self.assertEqual(
            self.request(
                "POST", "/api/jobs", {"kind": "wait", "payload": {"seconds": 9999}}
            )[0],
            400,
        )
        self.assertEqual(self.request("GET", "/api/jobs?limit=-1")[0], 400)
        self.assertEqual(self.request("POST", "/api/jobs", [1, 2])[0], 400)

    def test_packaged_dashboard_assets(self):
        for path in ("/", "/style.css", "/app.js"):
            status, body = self.request("GET", path, auth=False)
            self.assertEqual(status, 200)
            self.assertGreater(len(body), 100)

    def test_dead_replay_endpoint(self):
        queue = Queue(self.path)
        try:
            ident = queue.submit("sum", {"values": []}, max_attempts=1)
            queue.fail(queue.claim(), "failure")
        finally:
            queue.close()
        self.assertEqual(
            self.request("POST", "/api/jobs/" + ident + "/replay", {})[0], 200
        )
        self.assertEqual(
            self.request("POST", "/api/jobs/" + ident + "/replay", {})[0], 400
        )

    def test_public_bind_requires_strong_token(self):
        with self.assertRaises(ValueError):
            make_server(self.path, host="0.0.0.0", port=0)
