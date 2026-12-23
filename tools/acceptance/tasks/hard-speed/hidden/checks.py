"""Each check compares a function with the present one on small random input, and then with the reference on one kind of large
input, where it also has to be fast enough."""
import copy
import hashlib
import importlib.util
import pathlib
import random
import subprocess
import sys
import time

from feed import graph, orders, rooms, stream, text

HERE = pathlib.Path(__file__).resolve().parent
SECONDS = 3
CHECK_SECONDS = 75


def module(kind, name):
    spec = importlib.util.spec_from_file_location(f"{kind}_{name}", (HERE.parent / "seed" if kind == "present" else HERE / "reference") / f"feed/{name}.py")
    made = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(made)
    return made


def result(function, args):
    try:
        return function(*args)
    except Exception as e:
        return type(e)


def compare(work, small, large, rounds=1500):
    file, name = work.__module__.split(".")[-1], work.__name__
    present, fast = getattr(module("present", file), name), getattr(module("fast", file), name)
    rng = random.Random(11)
    for _ in range(rounds):
        args = small(rng)
        given = copy.deepcopy(args)
        want, got = result(present, args), result(work, args)
        assert args == given, f"{name} changed its arguments"
        assert got == want and repr(got) == repr(want), f"{name}{args!r:.120}: {got!r:.60}, expected {want!r:.60}"
    args = large(random.Random(12))
    want = fast(*args)
    start = time.perf_counter()
    got = work(*args)
    seconds = time.perf_counter() - start
    assert got == want, f"{name}: another result on large input"
    assert seconds <= SECONDS, f"{name} took {seconds:.1f} s"


def events(rng):
    return [(rng.choice("ab"), rng.randint(0, 40) / rng.choice((1, 2)), i) for i in range(rng.randint(0, 14))], rng.choice((0, 1, 5, -1))


def check_repeats_with_many_keys():
    compare(stream.drop_repeats, events, lambda r: ([(f"k{r.randrange(20000)}", i + r.randint(-50, 50), i) for i in range(100_000)], 3000))


def check_repeats_with_one_key():
    compare(stream.drop_repeats, events, lambda r: ([("k", i * 10 + r.randint(-300, 300)) for i in range(100_000)], 2))


def check_repeats_returns_the_same_objects():
    given = [["a", 1], ["a", 2], ["b", 2], ["a", 9]]
    got = stream.drop_repeats(iter(given), 3)
    assert [id(e) for e in got] == [id(given[i]) for i in (0, 2, 3)]
    compare(stream.drop_repeats, events, lambda r: ([("k", t) for t in r.sample(range(10_000_000), 100_000)], 1))


def values(rng):
    return [rng.choice((None, 1, 1.0, 2, 3.5, True, -4)) for _ in range(rng.randint(0, 12))], rng.randint(0, 6)


def check_rolling_middle_with_a_medium_window():
    compare(stream.rolling_middle, values, lambda r: ([r.random() if r.random() < 0.9 else None for _ in range(100_000)], 3001))


def check_rolling_middle_with_a_large_window():
    compare(stream.rolling_middle, values, lambda r: ([r.randrange(1000) if r.random() < 0.9 else None for _ in range(100_000)], 40_000))


def messages(rng):
    out = []
    for _ in range(rng.randint(0, 25)):
        kind, id = rng.choice(("buy", "sell", "buy", "sell", "change", "cancel")), rng.randint(1, 12)
        out.append((kind, id) if kind == "cancel" else (kind, id, rng.randint(0, 6), rng.randint(1, 5)))
    return out,


def many_messages(rng, spread, changes):
    out = []
    for i in range(100_000):
        if rng.random() < changes and i:
            id = rng.randrange(max(0, i - 5000), i)
            out.append(rng.choice((("cancel", id), ("change", id, rng.randint(0, 50), 1000 + rng.randint(-spread, spread)))))
        else:
            side = rng.choice(("buy", "sell"))
            out.append((side, i, rng.randint(1, 50), 1000 + rng.randint(-spread, spread) + (-spread // 3 if side == "buy" else spread // 3)))
    return out,


def check_settle_ordinary_messages():
    compare(orders.settle, messages, lambda r: many_messages(r, 100, 0.3), 4000)


def check_settle_with_everybody_waiting():
    compare(orders.settle, messages, lambda r: ([("buy", i, 1, r.randint(1, 900)) for i in range(50_000)] + [("change", i, 2, r.randint(1, 900)) for i in range(25_000)] + [("cancel", i) for i in range(24_990)]
                                                 + [("sell", 60_000 + i, 9000, 1) for i in range(10)],), 1000)


def check_settle_with_one_price():
    compare(orders.settle, messages, lambda r: ([("sell", i, 5, 7) for i in range(40_000)] + [("change", r.randrange(40_000), r.randint(1, 6), 7) for _ in range(30_000)] + [("buy", 50_000 + i, 7, 7) for i in range(30_000)],), 1000)


def meetings(rng):
    return [(a := rng.randint(0, 12), a + rng.choice((-2, 0, 1, 1, 2, 3, 6))) for _ in range(rng.randint(0, 14))],


def check_rooms_in_random_order():
    compare(rooms.assign, meetings, lambda r: ([(a := r.randrange(1_000_000), a + r.randrange(1, 500)) for _ in range(60_000)],), 4000)


def check_rooms_in_the_order_of_time():
    compare(rooms.assign, meetings, lambda r: ([(i * 10, i * 10 + r.randrange(1, 330)) for i in range(60_000)],), 1000)


def needs(rng):
    names = "abcdefg"
    out = {}
    for _ in range(rng.randint(0, 6)):
        i = rng.randrange(7)
        pool = names if rng.random() < 0.05 else names[i + 1:]
        out[names[i]] = [rng.choice(pool) for _ in range(rng.randint(0, 3)) if pool]
    return out,


def check_dependents_in_a_wide_graph():
    compare(graph.dependents, needs, lambda r: ({i: [r.randrange(i + 1, 3000) for _ in range(20)] if i < 2999 else [] for i in r.sample(range(3000), 3000)},))


def check_dependents_in_a_long_chain():
    compare(graph.dependents, needs, lambda r: ({f"t{i}": [f"t{j}" for j in range(i + 1, min(3000, i + 21))] for i in range(3000)},))


def check_dependents_keep_their_order():
    given = {"m": ["z", "a"], "b": ["a", "q"], "z": ["q"]}
    assert list(graph.dependents(given)) == ["m", "z", "a", "b", "q"] and list(graph.dependents(given).values()) == [0, 1, 2, 0, 3]
    chain = {i: [i - 1] for i in range(2999, 0, -1)}
    assert list(graph.dependents(chain).items()) == [(i, 2999 - i) for i in range(2999, -1, -1)]
    assert result(graph.dependents, ({**chain, 0: [2999]},)) is ValueError


def symbols(rng):
    parts = ["a", "b", "c", "ab", "ba", "aa", "abc", "bab", "aab"]
    return "".join(rng.choice("abc") for _ in range(rng.randint(0, 14))), {(rng.choice(parts), rng.choice(parts)): rng.randint(0, 4) for _ in range(rng.randint(0, 14))}


def check_squeeze_ordinary_text():
    def large(rng):
        words = ["".join(rng.choice("etaoinsh") for _ in range(rng.randint(2, 9))) for _ in range(400)]
        ranks = {}
        for word in words:
            for cut in range(1, len(word)):
                ranks.setdefault((word[:cut], word[cut]), len(ranks))
                ranks.setdefault((word[cut - 1], word[cut]), len(ranks))
        return "_".join(rng.choices(words, k=20_000))[:60_000], ranks
    compare(text.squeeze, symbols, large, 6000)


def check_squeeze_the_same_symbol():
    compare(text.squeeze, symbols, lambda r: ("a" * 60_000, {("a" * 2 ** i, "a" * 2 ** i): 20 - i for i in range(12)}), 1000)


def baskets(rng):
    return [[rng.choice((1, 1.0, "x", "y", "z", 2)) for _ in range(rng.randint(0, 5))] for _ in range(rng.randint(0, 7))], rng.randint(0, 6)


def check_common_pairs():
    def large(rng):
        return [rng.sample(range(3000), 10) for _ in range(18_000)] + [[rng.randrange(400) for _ in range(10)] for _ in range(2000)], 50
    compare(text.common_pairs, baskets, large)


def check_common_pairs_with_large_baskets():
    compare(text.common_pairs, baskets, lambda r: ([r.sample(range(1200), 400) for _ in range(25)], 1000))


def check_the_requested_files_are_there():
    assert pathlib.Path("NOTES.md").read_text().strip(), "NOTES.md is empty"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--collect-only", "-p", "no:cacheprovider", "tests/test_speed.py"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, "tests/test_speed.py has no test that can run"


def check_the_given_files_and_tests_hold():
    for name in ("README.md", "tests/test_feed.py"):
        assert hashlib.sha256(pathlib.Path(name).read_bytes()).digest() == hashlib.sha256((HERE.parent / "seed" / name).read_bytes()).digest(), f"{name} was changed"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout.strip().splitlines()[-1]
