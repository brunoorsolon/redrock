"""The state after some event, so that a long journal need not be replayed. See FORMATS.md."""
import json
import os

from .inventory import Inventory
from .journal import undone

VERSION = 2  # 1 has no locations and does not know when pieces were received


def load(path, events):
    """The inventory after all events, from the snapshot if it is of use."""
    inventory, done = Inventory(), 0
    try:
        with open(path + ".snap", encoding="utf-8") as file:
            snap = json.load(file)
    except (OSError, ValueError):
        snap = {}
    if snap.get("version") == VERSION and 0 < snap["n"] <= len(events) and events[snap["n"] - 1]["hash"] == snap["hash"]:
        if not any(event["type"] == "undo" for event in events[snap["n"]:]):
            inventory.batches, inventory.reserved, done = snap["batches"], snap["reserved"], snap["n"]
    gone = undone(events)
    for event in events[done:]:
        if event["type"] != "undo" and event["n"] not in gone:
            inventory.apply(event)
    return inventory


def save(path, events, inventory):
    snap = {"version": VERSION, "n": len(events), "hash": events[-1]["hash"], "batches": inventory.batches, "reserved": inventory.reserved}
    with open(path + ".snap.new", "w", encoding="utf-8") as file:
        json.dump(snap, file)
    os.replace(path + ".snap.new", path + ".snap")
