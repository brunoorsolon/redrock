from bisect import bisect_left, insort


def drop_repeats(events, window):
    kept, times = [], {}
    for event in events:
        key, t = event[0], event[1]
        own = times.setdefault(key, [])
        i = bisect_left(own, t)
        if (i < len(own) and abs(t - own[i]) <= window) or (i and abs(t - own[i - 1]) <= window):
            continue
        own.insert(i, t)
        kept.append(event)
    return kept


def rolling_middle(values, size):
    if size < 1:
        raise ValueError("size must be at least 1")
    values, window, out = list(values), [], []
    for i, v in enumerate(values):
        if i >= size and values[i - size] is not None:
            del window[bisect_left(window, values[i - size])]
        if v is not None:
            insort(window, v)
        out.append(window[(len(window) - 1) // 2] if window else None)
    return out
