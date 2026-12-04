import concurrent.futures
import tempfile
import unittest
from pathlib import Path
from lantern import Queue, LeaseLost


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "jobs.db"
        self.now = 100.0
        self.q = Queue(self.path, clock=lambda: self.now)

    def tearDown(self):
        self.q.close()
        self.tmp.cleanup()

    def test_durable_result_and_history(self):
        ident = self.q.submit("sum", [1, 2])
        self.q.complete(self.q.claim(), 3)
        second = Queue(self.path)
        try:
            self.assertEqual(second.inspect(ident)["result"], 3)
            self.assertEqual(
                [x["action"] for x in second.history(ident)],
                ["submitted", "claimed", "completed"],
            )
        finally:
            second.close()

    def test_deduplication(self):
        ident = self.q.submit("x", {}, dedupe_key="invoice:1")
        self.assertEqual(self.q.submit("x", {}, dedupe_key="invoice:1"), ident)

    def test_priority_and_delay(self):
        self.q.submit("later", {}, delay=10, priority=100)
        self.q.submit("low", {}, priority=1)
        self.q.submit("high", {}, priority=2)
        self.assertEqual(self.q.claim().kind, "high")
        self.assertEqual(self.q.claim().kind, "low")
        self.assertIsNone(self.q.claim())

    def test_lease_fences_stale_worker(self):
        ident = self.q.submit("x", {})
        old = self.q.claim(lease_seconds=5)
        self.now += 5
        new = self.q.claim()
        self.assertEqual(new.id, ident)
        self.assertNotEqual(old.token, new.token)
        with self.assertRaises(LeaseLost):
            self.q.complete(old)
        self.q.complete(new)

    def test_retry_backoff_and_dead_letter(self):
        ident = self.q.submit("x", {}, max_attempts=2)
        self.q.fail(self.q.claim(), "transient", retry_base=2)
        self.assertIsNone(self.q.claim())
        self.now += 2
        self.q.fail(self.q.claim(), "permanent")
        self.assertEqual(self.q.inspect(ident)["status"], "dead")
        self.assertIsNone(self.q.claim())

    def test_expired_final_attempt_is_dead(self):
        ident = self.q.submit("x", {}, max_attempts=1)
        self.q.claim(lease_seconds=1)
        self.now += 1
        self.assertIsNone(self.q.claim())
        self.assertEqual(self.q.inspect(ident)["status"], "dead")

    def test_heartbeat(self):
        self.q.submit("x", {})
        job = self.q.claim(lease_seconds=2)
        self.now += 1
        self.q.heartbeat(job, lease_seconds=10)
        self.now += 2
        self.assertIsNone(self.q.claim())
        self.q.complete(job)

    def test_atomic_claim_under_contention(self):
        for i in range(20):
            self.q.submit("x", i)

        def worker(_):
            q = Queue(self.path, clock=lambda: self.now)
            try:
                job = q.claim()
                return job.id if job else None
            finally:
                q.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(worker, range(25)))
        ids = [x for x in ids if x]
        self.assertEqual(len(ids), 20)
        self.assertEqual(len(set(ids)), 20)

    def test_invalid_json_does_not_create_job(self):
        with self.assertRaises(ValueError):
            self.q.submit("x", float("nan"))
        self.assertEqual(self.q.stats(), {})
