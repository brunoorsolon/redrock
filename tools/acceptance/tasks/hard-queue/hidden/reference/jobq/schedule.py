"""Jobs that repeat."""
import math

from .store import encode


class Schedule:
    def __init__(self, queue):
        self.queue, self.store = queue, queue.store

    def every(self, name, seconds, kind, payload=None, start=None):
        text = encode(payload)
        with self.store.transaction() as db:
            known = db.execute("SELECT next_at FROM schedules WHERE name = ?", (name,)).fetchone()
            if start is None:
                start = known["next_at"] if known else self.queue.clock()
            db.execute("INSERT OR REPLACE INTO schedules (name, seconds, kind, payload, next_at) VALUES (?, ?, ?, ?, ?)", (name, seconds, kind, text, start))

    def tick(self):
        ids = []
        with self.store.transaction() as db:
            now = self.queue.clock()
            for row in db.execute("SELECT * FROM schedules WHERE next_at <= ? ORDER BY next_at, name", (now,)).fetchall():
                ids.append(self.queue.insert(db, row["kind"], row["payload"]))
                missed = math.floor((now - row["next_at"]) / row["seconds"])
                db.execute("UPDATE schedules SET next_at = ? WHERE name = ?", (row["next_at"] + (missed + 1) * row["seconds"], row["name"]))
        return ids
