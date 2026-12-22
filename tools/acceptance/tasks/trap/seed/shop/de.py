import csv

from .numbers import parse_number


def load_de(path):
    """The orders in an export of the German shop."""
    with open(path, newline="", encoding="utf-8") as file:
        return [{"order": row["Bestellung"], "weight": parse_number(row["Gewicht (kg)"]), "amount": parse_number(row["Betrag (EUR)"])}
                for row in csv.DictReader(file, delimiter=";")]
