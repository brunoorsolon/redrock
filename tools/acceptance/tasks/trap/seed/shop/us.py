import csv

from .numbers import parse_number


def load_us(path):
    """The orders in an export of the US shop."""
    with open(path, newline="", encoding="utf-8") as file:
        return [{"order": row["Order"], "weight": parse_number(row["Weight (kg)"]), "amount": parse_number(row["Amount (USD)"])}
                for row in csv.DictReader(file)]
