"""The database file: one connection per thread, and transactions."""
import contextlib
import json
import sqlite3
import threading

TABLES = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    priority INTEGER NOT NULL,
    key TEXT,
    state TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL,
    created_at REAL NOT NULL,
    run_at REAL NOT NULL,
    finished_at REAL,
    worker TEXT,
    token TEXT,
    lease_until REAL,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    result TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs (state, run_at);
CREATE TABLE IF NOT EXISTS schedules (
    name TEXT PRIMARY KEY,
    seconds REAL NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    next_at REAL NOT NULL
);
"""


class Store:
    def __init__(self, path):
        self.path = str(path)
        self._local = threading.local()
        self.connection().executescript(TABLES)

    def connection(self):
        if not hasattr(self._local, "connection"):
            connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            connection.row_factory = sqlite3.Row
            self._local.connection = connection
        return self._local.connection

    @contextlib.contextmanager
    def transaction(self):
        connection = self.connection()
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        connection.execute("COMMIT")


def encode(value):
    return json.dumps(value, default=str)


def decode(text):
    return None if text is None else json.loads(text)
