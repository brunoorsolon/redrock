from heapq import heapify, heappop, heappush


def squeeze(symbols, ranks):
    symbols = list(symbols)
    n = len(symbols)
    before, after = list(range(-1, n - 1)), list(range(1, n + 1))
    heap = []
    for i in range(n - 1):
        rank = ranks.get((symbols[i], symbols[i + 1]))
        if rank is not None:
            heap.append((rank, i, i + 1, symbols[i], symbols[i + 1]))
    heapify(heap)
    alive = [True] * n

    def look(i):
        j = after[i]
        if j < n:
            rank = ranks.get((symbols[i], symbols[j]))
            if rank is not None:
                heappush(heap, (rank, i, j, symbols[i], symbols[j]))
    while heap:
        _, i, j, a, b = heappop(heap)
        if not (alive[i] and after[i] == j and symbols[i] is a and symbols[j] is b):
            continue
        symbols[i], alive[j], after[i] = a + b, False, after[j]
        if after[i] < n:
            before[after[i]] = i
        look(i)
        if before[i] >= 0:
            look(before[i])
    return [s for s, here in zip(symbols, alive) if here]


def common_pairs(baskets, n):
    counts = {}
    for basket in baskets:
        items = list(dict.fromkeys(basket))
        for i, a in enumerate(items):
            for b in items[i + 1:]:
                if (b, a) in counts:
                    counts[b, a] += 1
                else:
                    counts[a, b] = counts.get((a, b), 0) + 1
    return [(*pair, count) for pair, count in sorted(counts.items(), key=lambda item: -item[1])[:n]]
