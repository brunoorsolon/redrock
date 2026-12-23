"""CSV files for others: the export for the web shop, and the import of a stock count."""
import csv

from .errors import StockError
from .inventory import MAIN, location
from .journal import undone


def export(events, inventory, file):
    gone, last, on_hand = undone(events), {}, {}
    for event in events:
        if event["n"] in gone:
            continue
        place = event.get("sku"), event.get("loc", MAIN)
        if event["type"] in ("receive", "ship"):
            last[event["sku"]] = event["n"]
            on_hand[place] = on_hand.get(place, 0) + (event["qty"] if event["type"] == "receive" else -event["qty"])
        elif event["type"] == "count" and event["qty"] != on_hand.get(place, 0):
            last[event["sku"]] = event["n"]
            on_hand[place] = event["qty"]
        elif event["type"] == "transfer":
            for name, qty in (("from", -event["qty"]), ("to", event["qty"])):
                place = event["sku"], event[name]
                on_hand[place] = on_hand.get(place, 0) + qty
    writer = csv.writer(file, lineterminator="\n")
    writer.writerow(["sku", "on_hand", "available", "value", "last_movement"])
    for sku in inventory.skus():
        writer.writerow([sku, inventory.on_hand(sku), inventory.available(sku), inventory.value(sku), last.get(sku, "")])


def export_by_location(inventory, file):
    writer = csv.writer(file, lineterminator="\n")
    writer.writerow(["sku", "location", "on_hand", "available", "value"])
    for sku in inventory.skus():
        for place in inventory.places(sku):
            writer.writerow([sku, place, inventory.on_hand(sku, place), inventory.available(sku, place), inventory.value(sku, place)])


def read_count(path):
    """[(sku, pieces, location)] of a file with the columns sku and counted, in any order and with others between them."""
    with open(path, encoding="utf-8", newline="") as file:
        rows = csv.DictReader(file)
        if not {"sku", "counted"} <= set(rows.fieldnames or ()):
            raise StockError("the file needs the columns sku and counted")
        out = []
        for row in rows:
            if not row["sku"] or not (row["counted"] or "").isdecimal():
                raise StockError(f"line {rows.line_num} is wrong")
            out.append((row["sku"], int(row["counted"]), location(row.get("location") or MAIN)))
        return out
