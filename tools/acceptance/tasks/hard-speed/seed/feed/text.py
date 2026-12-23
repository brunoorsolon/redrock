"""Functions over symbols and words."""


def squeeze(symbols, ranks):
    """Joins neighbours until no pair of neighbours is in `ranks`. The pair with the lowest rank goes first."""
    symbols = list(symbols)
    while True:
        best = None
        for i in range(len(symbols) - 1):
            rank = ranks.get((symbols[i], symbols[i + 1]))
            if rank is not None and (best is None or rank < best[0]):
                best = rank, i
        if best is None:
            return symbols
        i = best[1]
        symbols[i:i + 2] = [symbols[i] + symbols[i + 1]]


def common_pairs(baskets, n):
    """The n pairs of items that are together in most baskets, as (item, item, baskets)."""
    pairs = []
    for basket in baskets:
        items = []
        for item in basket:
            if item not in items:
                items.append(item)
        for i, a in enumerate(items):
            for b in items[i + 1:]:
                for pair in pairs:
                    if pair[:2] in ([a, b], [b, a]):
                        pair[2] += 1
                        break
                else:
                    pairs.append([a, b, 1])
    return [tuple(pair) for pair in sorted(pairs, key=lambda pair: -pair[2])[:n]]
