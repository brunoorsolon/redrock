"""Lists for people."""
from .journal import undone


def show(inventory, sku):
    return f"{sku}: {inventory.on_hand(sku)} on hand, {inventory.reservations(sku)} reserved, {inventory.available(sku)} available"


def low(inventory, below):
    return [f"{sku} {inventory.available(sku)}" for sku in inventory.skus() if inventory.available(sku) < below]


def value(inventory):
    cents = sum(map(inventory.value, inventory.skus()))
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
        lines.append(line + (" (undone)" if event["n"] in gone else ""))
    return lines
