"""Checks that nobody has changed a journal."""
from . import journal
from .errors import StockError


def audit(path):
    prev = ""
    events = journal.read(path)
    for n, event in enumerate(events, 1):
        if event["n"] != n or event["prev"] != prev or event["hash"] != journal.digest(event) or set(event) - {*journal.FIELDS, "hash"}:
            raise StockError(f"line {n} was changed")
        prev = event["hash"]
    return len(events)
