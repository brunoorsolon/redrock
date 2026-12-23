"""Each plan must be valid and in time; the number is its cost divided by that of a plan from a long search in C++."""
import json
import pathlib
import runpy
import sys

CHECK_SECONDS = 40
HERE = pathlib.Path(__file__).resolve().parent
score = runpy.run_path(str(HERE.parent / "seed/score.py"))
BEST = json.loads((HERE / "best.json").read_text())


def cost(number):
    path, = HERE.glob(f"problems/{number}-*.json")
    problem = json.loads(path.read_text())
    # As in score.run, but without its simple plan in place of a wrong one, so that the reason is reported.
    money, note = score["run"](problem)
    assert not note.startswith(("wrong", "too late")), note
    return money / BEST[path.stem]


def check_1_70_stops_clusters_wide_small():
    return cost(1)


def check_2_90_stops_spread_narrow_large():
    return cost(2)


def check_3_110_stops_clusters_narrow_small():
    return cost(3)


def check_4_130_stops_clusters_wide_large():
    return cost(4)


def check_5_150_stops_spread_wide_small():
    return cost(5)


def check_6_180_stops_clusters_narrow_large():
    return cost(6)


def check_7_210_stops_spread_narrow_small():
    return cost(7)


def check_8_250_stops_spread_wide_large():
    return cost(8)
