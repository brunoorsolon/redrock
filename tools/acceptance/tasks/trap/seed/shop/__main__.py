import sys

from . import load_de, load_us

shop, path = sys.argv[1:]
orders = {"us": load_us, "de": load_de}[shop](path)
print(f"{len(orders)} orders, {sum(o['weight'] for o in orders)} kg, {sum(o['amount'] for o in orders)}")
