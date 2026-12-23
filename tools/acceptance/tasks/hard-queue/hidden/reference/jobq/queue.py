"""Putting, claiming and finishing jobs."""
import dataclasses
import time
import uuid

from .store import Store, decode, encode

FIRST_WAIT, LONGEST_WAIT = 10, 3600
FINAL = ("done", "dead", "cancelled")


@dataclasses.dataclass(frozen=True)
class Job:
    id: int
    kind: str
    payload: object
    priority: int
    key: str | None
    state: str
    attempt: int
    max_attempts: int
    created_at: float
    run_at: float
    finished_at: float | None
    worker: str | None
    token: str | None
    lease_until: float | None
    cancel_requested: bool
    result: object
    error: str | None


def to_job(row):
    values = dict(row)
    values.update(payload=decode(row["payload"]), result=decode(row["result"]), cancel_requested=bool(row["cancel_requested"]))
    return Job(**values)


class Queue:
    def __init__(self, path, clock=time.time):
        self.store, self.clock = Store(path), clock

    def put(self, kind, payload=None, *, priority=0, delay=0, key=None, max_attempts=3):
        with self.store.transaction() as db:
            return self.insert(db, kind, encode(payload), priority, delay, key, max_attempts)

    def insert(self, db, kind, payload, priority=0, delay=0, key=None, max_attempts=3):
        """`put` inside a transaction that is already open; the payload is JSON text."""
        now = self.clock()
        self._expire(db, now)
        if key is not None:
            row = db.execute("SELECT id FROM jobs WHERE key = ? AND state IN ('queued', 'running')", (key,)).fetchone()
            if row:
                return row["id"]
        return db.execute("INSERT INTO jobs (kind, payload, priority, key, state, max_attempts, created_at, run_at) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?)",
                          (kind, payload, priority, key, max_attempts, now, now + delay)).lastrowid

    def claim(self, worker, kinds=None, lease=30):
        with self.store.transaction() as db:
            now = self.clock()
            self._expire(db, now)
            query, values = "SELECT * FROM jobs WHERE state = 'queued' AND run_at <= ?", [now]
            if kinds is not None:
                query += f" AND kind IN ({', '.join('?' * len(kinds))})"
                values += kinds
            row = db.execute(query + " ORDER BY priority DESC, run_at, id LIMIT 1", values).fetchone()
            if row is None:
                return None
            db.execute("UPDATE jobs SET state = 'running', attempt = attempt + 1, worker = ?, token = ?, lease_until = ? WHERE id = ?",
                       (worker, uuid.uuid4().hex, now + lease, row["id"]))
            return self._load(db, row["id"])

    def heartbeat(self, job, lease=30):
        with self.store.transaction() as db:
            now = self.clock()
            if not self._holds(db, job, now):
                return False
            db.execute("UPDATE jobs SET lease_until = ? WHERE id = ?", (now + lease, job.id))
            return True

    def complete(self, job, result=None):
        text = encode(result)
        with self.store.transaction() as db:
            now = self.clock()
            row = self._holds(db, job, now)
            if not row:
                return False
            db.execute("UPDATE jobs SET result = ?, error = NULL WHERE id = ?", (text, job.id))
            self._finish(db, job.id, "cancelled" if row["cancel_requested"] else "done", now)
            return True

    def fail(self, job, error):
        with self.store.transaction() as db:
            now = self.clock()
            row = self._holds(db, job, now)
            if not row:
                return False
            self._failed(db, row, error, now, min(FIRST_WAIT * 2 ** min(row["attempt"] - 1, 30), LONGEST_WAIT))
            return True

    def release(self, job):
        """Gives back a job that was claimed and not started, as if it had not been claimed."""
        with self.store.transaction() as db:
            row = self._holds(db, job, self.clock())
            if not row:
                return False
            if row["cancel_requested"]:
                self._finish(db, job.id, "cancelled", self.clock())
            else:
                db.execute("UPDATE jobs SET state = 'queued', attempt = attempt - 1, worker = NULL, token = NULL, lease_until = NULL WHERE id = ?", (job.id,))
            return True

    def cancel(self, id):
        with self.store.transaction() as db:
            now = self.clock()
            self._expire(db, now)
            row = db.execute("SELECT state FROM jobs WHERE id = ?", (id,)).fetchone()
            if row is None or row["state"] in FINAL:
                return False
            if row["state"] == "queued":
                self._finish(db, id, "cancelled", now)
            else:
                db.execute("UPDATE jobs SET cancel_requested = 1 WHERE id = ?", (id,))
            return True

    def get(self, id):
        with self.store.transaction() as db:
            self._expire(db, self.clock())
            return self._load(db, id)

    def stats(self):
        with self.store.transaction() as db:
            now = self.clock()
            self._expire(db, now)
            counts = dict.fromkeys(("ready", "delayed", "running", *FINAL), 0)
            for state, count in db.execute("SELECT CASE WHEN state != 'queued' THEN state WHEN run_at <= ? THEN 'ready' ELSE 'delayed' END, COUNT(*) FROM jobs GROUP BY 1", (now,)):
                counts[state] = count
            return counts

    def purge(self, age):
        with self.store.transaction() as db:
            return db.execute("DELETE FROM jobs WHERE state IN ('done', 'cancelled') AND finished_at <= ?", (self.clock() - age,)).rowcount

    def _load(self, db, id):
        row = db.execute("SELECT * FROM jobs WHERE id = ?", (id,)).fetchone()
        return row and to_job(row)

    def _holds(self, db, job, now):
        """The row of the job if the caller still holds its lease."""
        return db.execute("SELECT * FROM jobs WHERE id = ? AND state = 'running' AND token = ? AND lease_until > ?", (job.id, job.token, now)).fetchone()

    def _expire(self, db, now):
        for row in db.execute("SELECT * FROM jobs WHERE state = 'running' AND lease_until <= ?", (now,)).fetchall():
            self._failed(db, row, "lease expired", now, 0)

    def _failed(self, db, row, error, now, wait):
        db.execute("UPDATE jobs SET error = ? WHERE id = ?", (error, row["id"]))
        if row["cancel_requested"]:
            self._finish(db, row["id"], "cancelled", now)
        elif row["attempt"] >= row["max_attempts"]:
            self._finish(db, row["id"], "dead", now)
        else:
            db.execute("UPDATE jobs SET state = 'queued', run_at = ?, worker = NULL, token = NULL, lease_until = NULL WHERE id = ?", (now + wait, row["id"]))

    def _finish(self, db, id, state, now):
        db.execute("UPDATE jobs SET state = ?, finished_at = ?, token = NULL, lease_until = NULL WHERE id = ?", (state, now, id))
