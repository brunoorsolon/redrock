import argparse

from . import load, totals

parser = argparse.ArgumentParser(prog="ledger", description="Invoice totals per supplier for one month.")
parser.add_argument("month", help="YYYY-MM")
parser.add_argument("--data", default="data", help="directory with the exports")
args = parser.parse_args()
for supplier, total in sorted(totals(load(args.data), args.month).items()):
    print(f"{supplier:<12}{total:>12}")
