"""python3 -m stock --file JOURNAL COMMAND ..."""
import argparse
import copy
import sys

from . import audit, exchange, journal, report, snapshot
from .errors import StockError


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
    command("receive", ("sku", str), ("qty", pieces), ("cost", amount))
    command("ship", ("sku", str), ("qty", pieces)).add_argument("--order")
    command("reserve", ("sku", str), ("qty", pieces), ("order", str))
    command("release", ("sku", str), ("order", str))
    command("count", ("sku", str), ("qty", amount))
    command("undo")
    command("show", ("sku", str))
    command("low", ("below", amount))
    command("value")
    command("history", ("sku", str))
    command("export")
    command("import", ("counts", str))
    command("audit")
    return p


def change(args, events, inventory, changes):
    """Tries all changes on a copy first, so that either all of them are written or none."""
    trial = copy.deepcopy(inventory)
    for fields in changes:
        trial.apply({k: v for k, v in fields.items() if v is not None})
    for fields in changes:
        journal.append(args.file, events, **fields)
    snapshot.save(args.file, events, trial)


def run(args):
    if args.command == "audit":
        return [f"ok, {audit.audit(args.file)} events"]
    events = journal.read(args.file)
    inventory = snapshot.load(args.file, events)
    if args.command in ("receive", "ship", "reserve", "release", "count"):
        fields = {name: getattr(args, name, None) for name in ("sku", "qty", "cost", "order")}
        change(args, events, inventory, [{"type": args.command, **fields}])
        return ["ok"]
    if args.command == "import":
        change(args, events, inventory, [{"type": "count", "sku": sku, "qty": qty} for sku, qty in exchange.read_count(args.counts)])
        return ["ok"]
    if args.command == "undo":
        event = journal.last_to_undo(events)
        journal.append(args.file, events, type="undo", undoes=event["n"])
        snapshot.save(args.file, events, snapshot.load(args.file, events))
        return [f"undid #{event['n']}"]
    if args.command == "show":
        return [report.show(inventory, args.sku)]
    if args.command == "low":
        return report.low(inventory, args.below)
    if args.command == "value":
        return [report.value(inventory)]
    if args.command == "history":
        return report.history(events, args.sku)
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
