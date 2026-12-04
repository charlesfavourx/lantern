import contextlib
import json
import math
import sqlite3
import time
import uuid
from dataclasses import dataclass
from typing import Any, Optional


class LeaseLost(RuntimeError):
    """The caller no longer owns the job lease."""


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    payload: Any
    attempt: int
    token: str
    lease_until: float


class Queue:
    """Each instance owns one connection; use a separate instance per worker."""

    def __init__(self, path, *, clock=time.time):
        self.clock = clock
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
          id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('pending','running','done','dead')),
          priority INTEGER NOT NULL, available_at REAL NOT NULL,
          attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
          token TEXT, lease_until REAL, dedupe_key TEXT UNIQUE,
          last_error TEXT, result TEXT, created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workers (
          id TEXT PRIMARY KEY, state TEXT NOT NULL, job_id TEXT,
          started_at REAL NOT NULL, last_seen REAL NOT NULL,
          completed INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS ready_jobs ON jobs(status, available_at, priority);
        CREATE TABLE IF NOT EXISTS events (
          seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
          at REAL NOT NULL, action TEXT NOT NULL, detail TEXT
        );
        CREATE INDEX IF NOT EXISTS recent_events ON events(action,at);
        CREATE INDEX IF NOT EXISTS job_history ON events(job_id,seq);
        """)

    def close(self):
        self.db.close()

    @contextlib.contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _event(self, job_id, action, detail=None):
        self.db.execute(
            "INSERT INTO events(job_id,at,action,detail) VALUES(?,?,?,?)",
            (job_id, self.clock(), action, detail),
        )

    def submit(
        self, kind, payload, *, priority=0, delay=0, max_attempts=3, dedupe_key=None
    ):
        if not kind or not isinstance(kind, str):
            raise ValueError("kind must be a nonempty string")
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("delay must be finite and nonnegative")
        if type(priority) is not int:
            raise ValueError("priority must be an integer")
        if dedupe_key is not None and not isinstance(dedupe_key, str):
            raise ValueError("dedupe_key must be a string")
        encoded = json.dumps(payload, allow_nan=False)
        with self._transaction():
            if dedupe_key is not None:
                old = self.db.execute(
                    "SELECT id FROM jobs WHERE dedupe_key=?", (dedupe_key,)
                ).fetchone()
                if old:
                    return old["id"]
            job_id = uuid.uuid4().hex
            now = self.clock()
            self.db.execute(
                """INSERT INTO jobs(id,kind,payload,status,priority,available_at,
                max_attempts,dedupe_key,created_at) VALUES(?,?,?,'pending',?,?,?,?,?)""",
                (
                    job_id,
                    kind,
                    encoded,
                    priority,
                    now + delay,
                    max_attempts,
                    dedupe_key,
                    now,
                ),
            )
            self._event(job_id, "submitted")
            return job_id

    def _reclaim(self, now):
        expired = self.db.execute(
            "SELECT * FROM jobs WHERE status='running' AND lease_until<=?", (now,)
        ).fetchall()
        for row in expired:
            status = "dead" if row["attempts"] >= row["max_attempts"] else "pending"
            self.db.execute(
                """UPDATE jobs SET status=?, token=NULL, lease_until=NULL,
                available_at=?, last_error='lease expired' WHERE id=?""",
                (status, now, row["id"]),
            )
            self._event(row["id"], "lease_expired", status)

    def claim(self, *, lease_seconds=30, kind=None) -> Optional[Job]:
        if not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be finite and positive")
        with self._transaction():
            now = self.clock()
            self._reclaim(now)
            query = "SELECT * FROM jobs WHERE status='pending' AND available_at<=?"
            args = [now]
            if kind is not None:
                query += " AND kind=?"
                args.append(kind)
            row = self.db.execute(
                query + " ORDER BY priority DESC, created_at, id LIMIT 1", args
            ).fetchone()
            if row is None:
                return None
            token = uuid.uuid4().hex
            until = now + lease_seconds
            self.db.execute(
                "UPDATE jobs SET status='running', attempts=attempts+1, token=?, lease_until=? WHERE id=?",
                (token, until, row["id"]),
            )
            self._event(row["id"], "claimed", str(row["attempts"] + 1))
            return Job(
                row["id"],
                row["kind"],
                json.loads(row["payload"]),
                row["attempts"] + 1,
                token,
                until,
            )

    def _owned(self, job):
        row = self.db.execute(
            "SELECT * FROM jobs WHERE id=? AND status='running' AND token=? AND lease_until>?",
            (job.id, job.token, self.clock()),
        ).fetchone()
        if row is None:
            raise LeaseLost("job lease expired, was replaced, or is no longer running")
        return row

    def heartbeat(self, job, *, lease_seconds=30):
        if not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be finite and positive")
        with self._transaction():
            self._owned(job)
            until = self.clock() + lease_seconds
            self.db.execute("UPDATE jobs SET lease_until=? WHERE id=?", (until, job.id))
            return until

    def complete(self, job, result=None):
        encoded = json.dumps(result, allow_nan=False)
        with self._transaction():
            self._owned(job)
            self.db.execute(
                "UPDATE jobs SET status='done', result=?, token=NULL, lease_until=NULL WHERE id=?",
                (encoded, job.id),
            )
            self._event(job.id, "completed")

    def fail(self, job, error, *, retry_base=1, retry_cap=300):
        if not all(math.isfinite(x) and x >= 0 for x in (retry_base, retry_cap)):
            raise ValueError("retry delays must be finite and nonnegative")
        with self._transaction():
            row = self._owned(job)
            dead = row["attempts"] >= row["max_attempts"]
            delay = min(retry_cap, retry_base * 2 ** min(row["attempts"] - 1, 30))
            self.db.execute(
                """UPDATE jobs SET status=?, available_at=?, last_error=?,
                token=NULL, lease_until=NULL WHERE id=?""",
                (
                    "dead" if dead else "pending",
                    self.clock() + delay,
                    str(error)[:2000],
                    job.id,
                ),
            )
            self._event(
                job.id, "dead" if dead else "retry_scheduled", str(error)[:2000]
            )

    def inspect(self, job_id):
        row = self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        result = dict(row)
        result.pop("token")
        for name in ("payload", "result"):
            if result[name] is not None:
                result[name] = json.loads(result[name])
        return result

    def stats(self):
        return {
            row["status"]: row["n"]
            for row in self.db.execute(
                "SELECT status,count(*) AS n FROM jobs GROUP BY status"
            )
        }

    def history(self, job_id):
        return [
            dict(row)
            for row in self.db.execute(
                "SELECT * FROM events WHERE job_id=? ORDER BY seq", (job_id,)
            )
        ]

    @contextlib.contextmanager
    def _snapshot(self):
        self.db.execute("BEGIN")
        try:
            yield
        finally:
            self.db.execute("ROLLBACK")

    def list_jobs(self, *, status=None, limit=25, offset=0):
        with self._snapshot():
            return self._list_jobs(status=status, limit=limit, offset=offset)

    def _list_jobs(self, *, status=None, limit=25, offset=0):
        if status not in (None, "pending", "running", "done", "dead"):
            raise ValueError("unknown status")
        if (
            type(limit) is not int
            or not 1 <= limit <= 100
            or type(offset) is not int
            or offset < 0
        ):
            raise ValueError("invalid pagination")
        where, args = (" WHERE status=?", [status]) if status else ("", [])
        total = self.db.execute("SELECT count(*) FROM jobs" + where, args).fetchone()[0]
        rows = self.db.execute(
            """SELECT id,kind,status,priority,available_at,attempts,max_attempts,
            lease_until,last_error,created_at FROM jobs"""
            + where
            + " ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
            args + [limit, offset],
        )
        return {
            "items": [dict(row) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def replay(self, job_id):
        """Reset a dead job's attempt budget; retain its ID, dedupe key and history."""
        with self._transaction():
            row = self.db.execute(
                "SELECT status FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(job_id)
            if row["status"] != "dead":
                raise ValueError("only dead jobs can be replayed")
            self.db.execute(
                "UPDATE jobs SET status='pending',attempts=0,available_at=?,last_error=NULL,result=NULL,token=NULL,lease_until=NULL WHERE id=?",
                (self.clock(), job_id),
            )
            self._event(job_id, "replayed", "operator reset attempt budget")

    def worker_status(
        self, worker_id, *, state="idle", job_id=None, completed=0, failed=0
    ):
        now = self.clock()
        self.db.execute(
            """INSERT INTO workers(id,state,job_id,started_at,last_seen,completed,failed)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,
            job_id=excluded.job_id,last_seen=excluded.last_seen,
            completed=workers.completed+excluded.completed,failed=workers.failed+excluded.failed""",
            (worker_id, state, job_id, now, now, completed, failed),
        )

    def overview(self):
        with self._snapshot():
            return self._overview()

    def _overview(self):
        now = self.clock()
        counts = {name: 0 for name in ("pending", "running", "done", "dead")}
        counts.update(self.stats())
        ready = self.db.execute(
            "SELECT count(*),min(available_at) FROM jobs WHERE status='pending' AND available_at<=?",
            (now,),
        ).fetchone()
        recent = self.db.execute(
            "SELECT count(*) FROM events WHERE action='completed' AND at>=?",
            (now - 60,),
        ).fetchone()[0]
        workers = [
            dict(r)
            for r in self.db.execute(
                "SELECT * FROM workers ORDER BY last_seen DESC LIMIT 20"
            )
        ]
        for worker in workers:
            worker["online"] = (
                worker["state"] != "stopped" and now - worker["last_seen"] < 15
            )
        return {
            "counts": counts,
            "ready": ready[0],
            "scheduled": counts["pending"] - ready[0],
            "oldest_ready_seconds": (
                max(0, now - ready[1]) if ready[1] is not None else 0
            ),
            "completed_last_minute": recent,
            "workers": workers,
            "server_time": now,
        }
