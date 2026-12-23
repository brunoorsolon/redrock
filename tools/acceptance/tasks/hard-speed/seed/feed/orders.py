"""Matches buyers and sellers."""


def settle(messages):
    """Returns the trades (buy id, sell id, pieces, price) that a list of messages leads to.

    ("buy" | "sell", id, pieces, price)   a new order; it trades at once with waiting orders as far as possible
    ("change", id, pieces, price)         new values for a waiting order
    ("cancel", id)                        takes a waiting order back
    """
    waiting, trades = [], []

    def enter(side, id, pieces, price):
        while pieces:
            best = None
            for other in waiting:
                if other[0] == side or (other[3] > price if side == "buy" else other[3] < price):
                    continue
                if best is None or (other[3] < best[3] if side == "buy" else other[3] > best[3]):
                    best = other
            if best is None:
                waiting.append([side, id, pieces, price])
                return
            traded = min(pieces, best[2])
            trades.append((id, best[1], traded, best[3]) if side == "buy" else (best[1], id, traded, best[3]))
            pieces -= traded
            best[2] -= traded
            if not best[2]:
                waiting.remove(best)

    for message in messages:
        if message[0] in ("buy", "sell"):
            if any(order[1] == message[1] for order in waiting):
                raise ValueError(f"order {message[1]} is still waiting")
            enter(*message)
            continue
        for order in waiting:
            if order[1] == message[1]:
                break
        else:
            continue  # it has traded already
        if message[0] == "change" and message[3] == order[3] and 0 < message[2] <= order[2]:
            order[2] = message[2]  # keeps its place
            continue
        waiting.remove(order)
        if message[0] == "change":
            enter(order[0], *message[1:])
    return trades
