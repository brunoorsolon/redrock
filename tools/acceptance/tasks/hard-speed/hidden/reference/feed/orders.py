from heapq import heappop, heappush


def settle(messages):
    waiting, trades, heaps, serial = {}, [], {"buy": [], "sell": []}, 0

    def enter(side, id, pieces, price):
        nonlocal serial
        other = heaps["sell" if side == "buy" else "buy"]
        while pieces:
            while other and waiting.get(other[0][2].id) is not other[0][2]:
                heappop(other)
            if not other or (other[0][2].price > price if side == "buy" else other[0][2].price < price):
                order = waiting[id] = Order(side, id, pieces, price)
                serial += 1
                heappush(heaps[side], (price if side == "sell" else -price, serial, order))
                return
            best = other[0][2]
            traded = min(pieces, best.pieces)
            trades.append((id, best.id, traded, best.price) if side == "buy" else (best.id, id, traded, best.price))
            pieces -= traded
            best.pieces -= traded
            if not best.pieces:
                del waiting[best.id]

    for message in messages:
        order = waiting.get(message[1])
        if message[0] in ("buy", "sell"):
            if order:
                raise ValueError(f"order {message[1]} is still waiting")
            enter(*message)
        elif order:
            if message[0] == "change" and message[3] == order.price and 0 < message[2] <= order.pieces:
                order.pieces = message[2]
                continue
            del waiting[order.id]
            if message[0] == "change":
                enter(order.side, *message[1:])
    return trades


class Order:
    __slots__ = "side", "id", "pieces", "price"

    def __init__(self, *values):
        self.side, self.id, self.pieces, self.price = values
