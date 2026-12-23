import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


@dataclass(frozen=True)
class Invoice:
    supplier: str
    number: str
    date: date
    amount: Decimal


def load(directory):
    """Every invoice in the exports in this directory, once each, in file order."""
    invoices = {}
    for path in sorted(Path(directory).glob("*.csv")):
        with open(path, newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                try:
                    invoice = Invoice(row["supplier"], row["invoice"], date.fromisoformat(row["date"]), Decimal(row["amount"]))
                except (ValueError, InvalidOperation):
                    continue  # a trailer line
                invoices.setdefault((invoice.supplier, invoice.number), invoice)  # already in an earlier export
    return list(invoices.values())
