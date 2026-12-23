"""Jobs that repeat."""
from .store import encode


class Schedule:
    def __init__(self, queue):
        self.queue, self.store = queue, queue.store

    def every(self, name, seconds, kind, payload=None, start=None):
        text = encode(payload)
        with self.store.transaction() as db:
            if start is None:
                start = self.queue.clock()
            db.execute("INSERT OR REPLACE INTO schedules (name, seconds, kind, payload, next_at) VALUES (?, ?, ?, ?, ?)", (name, seconds, kind, text, start))

    def tick(self):
        ids = []
        db = self.store.connection()
        now = self.queue.clock()
        for row in db.execute("SELECT * FROM schedules WHERE next_at <= ? ORDER BY next_at, name", (now,)).fetchall():
            ids.append(self.queue.insert(db, row["kind"], row["payload"]))
            db.execute("UPDATE schedules SET next_at = ? WHERE name = ?", (now + row["seconds"], row["name"]))
        return ids
