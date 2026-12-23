"""Functions over a stream of events or values."""


def drop_repeats(events, window):
    """Leaves out events that repeat an earlier one with the same key within `window` seconds.

    events: (key, time, ...) tuples, mostly but not always in the order of time."""
    kept = []
    for event in events:
        for other in kept:
            if other[0] == event[0] and abs(event[1] - other[1]) <= window:
                break
        else:
            kept.append(event)
    return kept


def rolling_middle(values, size):
    """The median of the last `size` values at each place. None means that no value arrived."""
    if size < 1:
        raise ValueError("size must be at least 1")
    out = []
    values = list(values)
    for i in range(len(values)):
        window = sorted(v for v in values[max(0, i + 1 - size):i + 1] if v is not None)
        out.append(window[(len(window) - 1) // 2] if window else None)
    return out
