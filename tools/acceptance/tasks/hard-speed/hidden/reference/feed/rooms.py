from bisect import bisect_left, bisect_right


def assign(meetings):
    """Per room: the ordinary meetings, which never overlap, as sorted starts and ends; and the odd ones (end <= start).

    An odd meeting (a, b) collides with an ordinary one (s, e) if a < e and s < b, so if the ordinary one covers b..a; two odd ones
    never collide, because a < b2 <= a2 < b <= a is impossible."""
    rooms, out = [], []
    for start, end in meetings:
        for room, (starts, ends, odd) in enumerate(rooms, 1):
            if end > start:
                i = bisect_right(ends, start)  # the first ordinary meeting that ends after start
                if i < len(starts) and starts[i] < end:
                    continue
                if odd and any(start < b and a < end for a, b in odd):
                    continue
            else:
                i = bisect_right(ends, start)
                if i < len(starts) and starts[i] < end:
                    continue
            break
        else:
            rooms.append(([], [], []))
            room, (starts, ends, odd) = len(rooms), rooms[-1]
        if end > start:
            i = bisect_left(starts, start)
            starts.insert(i, start)
            ends.insert(i, end)
        else:
            odd.append((start, end))
        out.append(room)
    return out
