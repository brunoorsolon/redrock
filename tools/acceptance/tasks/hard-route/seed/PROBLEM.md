# The tours

`route.py` provides `plan(problem)`. It must return within **10 seconds**, measured by the clock on the wall, on one processor core; use the time, but keep a margin. A plan that is late, wrong or missing costs as much as the simple plan in `score.py`, and so does a worse one.

`problem` is a dictionary, as in `examples/*.json`:

- `depot`: `[x, y]`, where all vans start at time 0 and to which they return.
- `capacity`: how many parcels fit in one van.
- `stops`: a list of `{"x", "y", "parcels", "open", "close"}`. A stop is known by its place in the list, from 0.

`plan` returns a list of tours. Each tour is a list of stops in the order in which one van visits them. Every stop is in exactly one tour, and no tour has more parcels than `capacity`. There may be any number of vans.

A van needs as much time as the straight distance is long. If it arrives before `open` it waits until then. Each stop takes 5 units of time, and then the van drives on. It may arrive after `close`, but that costs money.

The cost of a plan is the sum of

- the length of all tours, with the way back to the depot,
- 60 for each tour, and
- 3 for each unit of time that a van arrives after `close`, for each stop.

The hidden problems have 60 to 250 stops and are made in the same way as the examples: some have their stops in clusters and some spread out, some have narrow times and some wide ones, and some have small vans and some large ones.
