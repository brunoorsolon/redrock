"""The journal file. See FORMATS.md."""
import hashlib
import json
import os

from .errors import StockError

FIELDS = ("n", "type", "sku", "qty", "cost", "order", "undoes", "loc", "from", "to", "prev")


def digest(event):
    body = {name: event[name] for name in FIELDS if name in event}
    return hashlib.sha256(json.dumps(body).encode()).hexdigest()


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def append(path, events, **fields):
    event = {"n": len(events) + 1, **{k: v for k, v in fields.items() if v is not None}, "prev": events[-1]["hash"] if events else ""}
    event = {name: event[name] for name in FIELDS if name in event}
    event["hash"] = digest(event)
    with open(path, "a", encoding="utf-8") as file:
        file.write(json.dumps(event) + "\n")
    events.append(event)
    return event


def undone(events):
    """The numbers of the events that were taken back."""
    return {event["undoes"] for event in events if event["type"] == "undo"}


def last_to_undo(events):
    gone = undone(events)
    for event in reversed(events):
        if event["type"] != "undo" and event["n"] not in gone:
            return event
    raise StockError("nothing to undo")
