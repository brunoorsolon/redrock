"""Lists for people."""
from .inventory import MAIN
from .journal import undone


def show(inventory, sku):
    def line(name, where=None):
        return f"{name}: {inventory.on_hand(sku, where)} on hand, {inventory.reservations(sku, where)} reserved, {inventory.available(sku, where)} available"
    places = inventory.places(sku)
    return [line(sku)] + ([line("  " + p, p) for p in places] if set(places) - {MAIN} else [])


def low(inventory, below, where=None):
    return [f"{sku} {inventory.available(sku, where)}" for sku in inventory.skus() if inventory.available(sku, where) < below]


def value(inventory, where=None):
    cents = sum(inventory.value(sku, where) for sku in inventory.skus())
    return f"{cents // 100}.{cents % 100:02d}"


def history(events, sku):
    gone, lines = undone(events), []
    for event in events:
        if event.get("sku") != sku:
            continue
        line = f"#{event['n']} {event['type']}"
        if "qty" in event:
            line += f" {event['qty']}"
        if "cost" in event:
            line += f" at {event['cost']}"
        if "order" in event:
            line += f" for {event['order']}"
        if "from" in event:
            line += f" from {event['from']} to {event['to']}"
        if event.get("loc", MAIN) != MAIN:
            line += f" in {event['loc']}"
        lines.append(line + (" (undone)" if event["n"] in gone else ""))
    return lines
