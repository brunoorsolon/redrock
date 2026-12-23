"""python3 -m stock --file JOURNAL COMMAND ..."""
import argparse
import copy
import sys

from . import audit, exchange, journal, report, snapshot
from .errors import StockError
from .inventory import MAIN, location


def pieces(text):
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError("must be a whole number above 0")
    return int(text)


def amount(text):
    if not text.isdecimal():
        raise argparse.ArgumentTypeError("must be a whole number")
    return int(text)


def parser():
    p = argparse.ArgumentParser(prog="stock")
    p.add_argument("--file", required=True)
    commands = p.add_subparsers(dest="command", required=True)

    def command(name, *arguments):
        c = commands.add_parser(name)
        for argument, kind in arguments:
            c.add_argument(argument, type=kind)
        return c
    def place(c, default=None):
        c.add_argument("--location", default=default)
    receive = command("receive", ("sku", str), ("qty", pieces), ("cost", amount))
    ship = command("ship", ("sku", str), ("qty", pieces))
    ship.add_argument("--order")
    for c in (receive, ship, command("reserve", ("sku", str), ("qty", pieces), ("order", str)), command("release", ("sku", str), ("order", str)),
              command("count", ("sku", str), ("qty", amount))):
        place(c, MAIN)
    command("transfer", ("sku", str), ("qty", pieces), ("source", str), ("target", str))
    command("undo")
    command("show", ("sku", str))
    place(command("low", ("below", amount)))
    place(command("value"))
    command("history", ("sku", str))
    command("export").add_argument("--by-location", action="store_true")
    command("import", ("counts", str))
    command("audit")
    return p


def change(args, events, inventory, changes):
    """Tries all changes on a copy first, so that either all of them are written or none."""
    trial = copy.deepcopy(inventory)
    for n, fields in enumerate(changes, len(events) + 1):
        trial.apply({"n": n, **{k: v for k, v in fields.items() if v is not None}})
    for fields in changes:
        journal.append(args.file, events, **fields)
    snapshot.save(args.file, events, trial)


def field(where):
    """The old program must be able to read an event in main, so that one does not name its location."""
    return None if where == MAIN else where


def run(args):
    if getattr(args, "location", None) is not None:
        args.location = location(args.location)
    if args.command == "audit":
        return [f"ok, {audit.audit(args.file)} events"]
    events = journal.read(args.file)
    inventory = snapshot.load(args.file, events)
    if args.command in ("receive", "ship", "reserve", "release", "count"):
        fields = {name: getattr(args, name, None) for name in ("sku", "qty", "cost", "order")}
        change(args, events, inventory, [{"type": args.command, **fields, "loc": field(args.location)}])
        return ["ok"]
    if args.command == "transfer":
        source, target = location(args.source), location(args.target)
        if source == target:
            raise StockError("the locations must differ")
        change(args, events, inventory, [{"type": "transfer", "sku": args.sku, "qty": args.qty, "from": source, "to": target}])
        return ["ok"]
    if args.command == "import":
        change(args, events, inventory, [{"type": "count", "sku": sku, "qty": qty, "loc": field(where)} for sku, qty, where in exchange.read_count(args.counts)])
        return ["ok"]
    if args.command == "undo":
        event = journal.last_to_undo(events)
        journal.append(args.file, events, type="undo", undoes=event["n"])
        snapshot.save(args.file, events, snapshot.load(args.file, events))
        return [f"undid #{event['n']}"]
    if args.command == "show":
        return report.show(inventory, args.sku)
    if args.command == "low":
        return report.low(inventory, args.below, args.location)
    if args.command == "value":
        return [report.value(inventory, args.location)]
    if args.command == "history":
        return report.history(events, args.sku)
    if args.by_location:
        exchange.export_by_location(inventory, sys.stdout)
    else:
        exchange.export(events, inventory, sys.stdout)
    return []


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        for line in run(args):
            print(line)
    except StockError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
