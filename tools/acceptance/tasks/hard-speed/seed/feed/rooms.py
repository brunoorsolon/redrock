"""Gives rooms to meetings."""


def assign(meetings):
    """The room number for each (start, end) meeting: the lowest room that is free all that time, given the bookings before it.

    A meeting may start when another one ends. A meeting that ends when it starts, or before, is odd but allowed."""
    booked, rooms = [], []
    for start, end in meetings:
        room = 1
        while any(r == room and start < e and s < end for s, e, r in booked):
            room += 1
        booked.append((start, end, room))
        rooms.append(room)
    return rooms
