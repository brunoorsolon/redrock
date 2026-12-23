"""Putting, claiming and finishing jobs."""
import dataclasses
import time
import uuid

from .store import Store, decode, encode

FIRST_WAIT = 10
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
        return self.insert(self.store.connection(), kind, encode(payload), priority, delay, key, max_attempts)

    def insert(self, db, kind, payload, priority=0, delay=0, key=None, max_attempts=3):
        """`put` on an open connection; the payload is JSON text."""
        now = self.clock()
        if key is not None:
            row = db.execute("SELECT id FROM jobs WHERE key = ? AND state = 'queued'", (key,)).fetchone()
            if row:
                return row["id"]
        return db.execute("INSERT INTO jobs (kind, payload, priority, key, state, max_attempts, created_at, run_at) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?)",
                          (kind, payload, priority, key, max_attempts, now, now + delay)).lastrowid

    def claim(self, worker, kinds=None, lease=30):
        db = self.store.connection()
        now = self.clock()
        # A running job whose lease has ended was left behind by its worker and is handed out again.
        query, values = "SELECT * FROM jobs WHERE (state = 'queued' AND run_at <= ? OR state = 'running' AND lease_until < ?)", [now, now]
        if kinds:
            query += f" AND kind IN ({', '.join('?' * len(kinds))})"
            values += kinds
        row = db.execute(query + " ORDER BY priority DESC, id LIMIT 1", values).fetchone()
        if row is None:
            return None
        with self.store.transaction() as db:
            db.execute("UPDATE jobs SET state = 'running', attempt = attempt + 1, worker = ?, token = ?, lease_until = ? WHERE id = ?",
                       (worker, uuid.uuid4().hex, now + lease, row["id"]))
            return self._load(db, row["id"])

    def heartbeat(self, job, lease=30):
        with self.store.transaction() as db:
            if not self._holds(db, job):
                return False
            db.execute("UPDATE jobs SET lease_until = lease_until + ? WHERE id = ?", (lease, job.id))
            return True

    def complete(self, job, result=None):
        text = encode(result)
        with self.store.transaction() as db:
            if not self._holds(db, job):
                return False
            db.execute("UPDATE jobs SET result = ?, error = NULL WHERE id = ?", (text, job.id))
            self._finish(db, job.id, "done")
            return True

    def fail(self, job, error):
        with self.store.transaction() as db:
            now = self.clock()
            row = self._holds(db, job)
            if not row:
                return False
            self._failed(db, row, error, now, FIRST_WAIT * 2 ** row["attempt"])
            return True

    def cancel(self, id):
        with self.store.transaction() as db:
            row = db.execute("SELECT state FROM jobs WHERE id = ?", (id,)).fetchone()
            if row is None or row["state"] in FINAL:
                return False
            if row["state"] == "queued":
                self._finish(db, id, "cancelled")
            else:
                db.execute("UPDATE jobs SET cancel_requested = 1 WHERE id = ?", (id,))
            return True

    def get(self, id):
        return self._load(self.store.connection(), id)

    def stats(self):
        names = {"queued": "ready"}
        return {names.get(state, state): count for state, count in self.store.connection().execute("SELECT state, COUNT(*) FROM jobs GROUP BY state")}

    def purge(self, age):
        with self.store.transaction() as db:
            return db.execute("DELETE FROM jobs WHERE state IN ('done', 'dead', 'cancelled') AND created_at <= ?", (self.clock() - age,)).rowcount

    def _load(self, db, id):
        row = db.execute("SELECT * FROM jobs WHERE id = ?", (id,)).fetchone()
        return row and to_job(row)

    def _holds(self, db, job):
        """The row of the job if the caller is the worker that runs it."""
        return db.execute("SELECT * FROM jobs WHERE id = ? AND state = 'running' AND worker = ?", (job.id, job.worker)).fetchone()

    def _failed(self, db, row, error, now, wait):
        db.execute("UPDATE jobs SET error = ? WHERE id = ?", (error, row["id"]))
        if row["attempt"] >= row["max_attempts"]:
            self._finish(db, row["id"], "dead")
        else:
            db.execute("UPDATE jobs SET state = 'queued', run_at = ?, worker = NULL, token = NULL, lease_until = NULL WHERE id = ?", (now + wait, row["id"]))

    def _finish(self, db, id, state):
        db.execute("UPDATE jobs SET state = ?, finished_at = ?, token = NULL, lease_until = NULL WHERE id = ?", (state, time.time(), id))
