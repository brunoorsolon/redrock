"""What is in stock, as the events of the journal make it."""
import bisect
import re

from .errors import StockError

MAIN = "main"


def location(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,19}", name):
        raise StockError(f"not a location: {name}")
    return name.lower()


class Inventory:
    """`where` is a location in every method, or None for all of them together."""
    def __init__(self):
        self.batches = {}   # sku -> {location: [[event that received them, pieces, cents per piece], ...]}, the oldest first
        self.reserved = {}  # sku -> {location: {order: pieces}}

    def skus(self):
        return sorted(self.batches)

    def places(self, sku):
        """The locations that have pieces or reservations."""
        return sorted(p for p in {*self.batches.get(sku, {}), *self.reserved.get(sku, {})} if self.on_hand(sku, p) or self.reservations(sku, p))

    @staticmethod
    def _at(table, sku, where):
        places = table.get(sku, {})
        return places.values() if where is None else [places[where]] if where in places else []

    def on_hand(self, sku, where=None):
        return sum(qty for batches in self._at(self.batches, sku, where) for _, qty, _ in batches)

    def reservations(self, sku, where=None):
        return sum(sum(orders.values()) for orders in self._at(self.reserved, sku, where))

    def available(self, sku, where=None):
        return self.on_hand(sku, where) - self.reservations(sku, where)

    def value(self, sku, where=None):
        return sum(qty * cost for batches in self._at(self.batches, sku, where) for _, qty, cost in batches)

    def apply(self, event):
        getattr(self, "_" + event["type"])(event, event.get("loc", MAIN))

    def _add(self, sku, where, batch):
        bisect.insort(self.batches.setdefault(sku, {}).setdefault(where, []), batch, key=lambda b: b[0])

    def _receive(self, event, where):
        self._add(event["sku"], where, [event["n"], event["qty"], event["cost"]])

    def _ship(self, event, where):
        sku, qty = event["sku"], event["qty"]
        own = self.reserved.get(sku, {}).get(where, {}).get(event.get("order"), 0)
        self._need(sku, qty, where, own)
        if own:
            self._reduce(sku, where, event["order"], qty)
        self._take(sku, where, qty)

    def _transfer(self, event, _):
        sku = event["sku"]
        self._need(sku, event["qty"], event["from"])
        for batch in self._take(sku, event["from"], event["qty"]):
            self._add(sku, event["to"], batch)

    def _reserve(self, event, where):
        sku, qty, order = event["sku"], event["qty"], event["order"]
        self._need(sku, qty, where)
        orders = self.reserved.setdefault(sku, {}).setdefault(where, {})
        orders[order] = orders.get(order, 0) + qty

    def _release(self, event, where):
        sku, order = event["sku"], event["order"]
        if order not in self.reserved.get(sku, {}).get(where, {}):
            raise StockError(f"{order} has no reservation of {sku}")
        del self.reserved[sku][where][order]

    def _count(self, event, where):
        sku, qty = event["sku"], event["qty"]
        if qty < self.reservations(sku, where):
            raise StockError(f"{self.reservations(sku, where)} of {sku} are reserved")
        more = qty - self.on_hand(sku, where)
        batches = self.batches.setdefault(sku, {}).setdefault(where, [])
        if more > 0:
            self._add(sku, where, [event["n"], more, batches[-1][2] if batches else 0])
        else:
            self._take(sku, where, -more)

    def _need(self, sku, qty, where, own=0):
        if qty > self.available(sku, where) + own:
            raise StockError(f"only {self.available(sku, where) + own} of {sku} available")

    def _reduce(self, sku, where, order, qty):
        orders = self.reserved[sku][where]
        orders[order] -= min(qty, orders[order])
        if not orders[order]:
            del orders[order]

    def _take(self, sku, where, qty):
        batches, taken = self.batches.get(sku, {}).get(where, []), []
        while qty:
            n, there, cost = batches[0]
            used = min(qty, there)
            taken.append([n, used, cost])
            batches[0][1] -= used
            qty -= used
            if not batches[0][1]:
                batches.pop(0)
        return taken
