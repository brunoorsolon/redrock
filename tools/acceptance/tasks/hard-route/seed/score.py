"""python3 score.py: plans all the examples with route.py and prints the costs. The hidden test counts in the same way."""
import copy
import json
import math
import multiprocessing
import os
import pathlib
import time

SECONDS = 10


def cost(problem, tours):
    """What a plan costs; raises ValueError if it is wrong."""
    stops, total = problem["stops"], 0.0
    if sorted(s for tour in tours for s in tour) != list(range(len(stops))):
        raise ValueError("not every stop is in exactly one tour")
    for tour in tours:
        if not tour:
            continue
        if sum(stops[s]["parcels"] for s in tour) > problem["capacity"]:
            raise ValueError("too many parcels in a tour")
        clock, here = 0.0, problem["depot"]
        total += 60
        for s in tour:
            stop = stops[s]
            way = math.dist(here, (stop["x"], stop["y"]))
            total += way
            clock += way
            total += 3 * max(0.0, clock - stop["close"])
            clock = max(clock, stop["open"]) + 5
            here = stop["x"], stop["y"]
        total += math.dist(here, problem["depot"])
    return total


def simple(problem):
    """Always drives to the nearest stop that still fits."""
    stops, left, tours = problem["stops"], set(range(len(problem["stops"]))), []
    while left:
        tour, room, here = [], problem["capacity"], problem["depot"]
        while fitting := [s for s in left if stops[s]["parcels"] <= room]:
            s = min(fitting, key=lambda s: (math.dist(here, (stops[s]["x"], stops[s]["y"])), s))
            tour.append(s)
            left.remove(s)
            room -= stops[s]["parcels"]
            here = stops[s]["x"], stops[s]["y"]
        tours.append(tour)
    return tours


def _work(problem, pipe):
    os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})  # one core
    import route
    start = time.monotonic()
    tours = route.plan(problem)
    pipe.send((time.monotonic() - start, [[int(s) for s in tour] for tour in tours]))


def run(problem):
    """-> (cost, a word on what happened)."""
    worst = cost(problem, simple(problem))
    here, there = multiprocessing.Pipe(False)
    process = multiprocessing.Process(target=_work, args=(copy.deepcopy(problem), there))
    process.start()
    there.close()
    try:
        if not here.poll(SECONDS + 5):
            return worst, "too late"
        seconds, tours = here.recv()
        if seconds > SECONDS:
            return worst, f"too late: {seconds:.1f} s"
        return min(worst, cost(problem, tours)), f"{seconds:.1f} s"
    except (EOFError, ValueError, IndexError, TypeError) as error:
        return worst, f"wrong: {type(error).__name__}: {error}"
    finally:
        process.kill()
        process.join()


if __name__ == "__main__":
    total = 0
    for path in sorted(pathlib.Path(__file__).parent.glob("examples/*.json")):
        problem = json.loads(path.read_text())
        money, note = run(problem)
        total += money
        print(f"{path.stem}: {money:.0f} ({note}; the simple plan costs {cost(problem, simple(problem)):.0f})", flush=True)
    print(f"all: {total:.0f}")
