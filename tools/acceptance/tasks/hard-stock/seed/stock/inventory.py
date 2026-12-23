"""What is in stock, as the events of the journal make it."""
from .errors import StockError


class Inventory:
    def __init__(self):
        self.batches = {}   # sku -> [[pieces, cents per piece], ...], the oldest first
        self.reserved = {}  # sku -> {order: pieces}

    def skus(self):
        return sorted(self.batches)

    def on_hand(self, sku):
        return sum(qty for qty, _ in self.batches.get(sku, []))

    def reservations(self, sku):
        return sum(self.reserved.get(sku, {}).values())

    def available(self, sku):
        return self.on_hand(sku) - self.reservations(sku)

    def value(self, sku):
        return sum(qty * cost for qty, cost in self.batches.get(sku, []))

    def apply(self, event):
        getattr(self, "_" + event["type"])(event)

    def _receive(self, event):
        self.batches.setdefault(event["sku"], []).append([event["qty"], event["cost"]])

    def _ship(self, event):
        sku, qty = event["sku"], event["qty"]
        own = self.reserved.get(sku, {}).get(event.get("order"), 0)
        if qty > self.available(sku) + own:
            raise StockError(f"only {self.available(sku) + own} of {sku} available")
        if own:
            self._reduce(sku, event["order"], qty)
        self._take(sku, qty)

    def _reserve(self, event):
        sku, qty, order = event["sku"], event["qty"], event["order"]
        if qty > self.available(sku):
            raise StockError(f"only {self.available(sku)} of {sku} available")
        orders = self.reserved.setdefault(sku, {})
        orders[order] = orders.get(order, 0) + qty

    def _release(self, event):
        sku, order = event["sku"], event["order"]
        if order not in self.reserved.get(sku, {}):
            raise StockError(f"{order} has no reservation of {sku}")
        del self.reserved[sku][order]

    def _count(self, event):
        sku, qty = event["sku"], event["qty"]
        if qty < self.reservations(sku):
            raise StockError(f"{self.reservations(sku)} of {sku} are reserved")
        more = qty - self.on_hand(sku)
        batches = self.batches.setdefault(sku, [])
        if more > 0:
            batches.append([more, batches[-1][1] if batches else 0])
        else:
            self._take(sku, -more)

    def _reduce(self, sku, order, qty):
        orders = self.reserved[sku]
        orders[order] -= min(qty, orders[order])
        if not orders[order]:
            del orders[order]

    def _take(self, sku, qty):
        batches = self.batches.get(sku, [])
        while qty:
            used = min(qty, batches[0][0])
            batches[0][0] -= used
            qty -= used
            if not batches[0][0]:
                batches.pop(0)
