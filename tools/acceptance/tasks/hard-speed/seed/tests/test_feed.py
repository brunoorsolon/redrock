import pytest

from feed.graph import dependents
from feed.orders import settle
from feed.rooms import assign
from feed.stream import drop_repeats, rolling_middle
from feed.text import common_pairs, squeeze


def test_drop_repeats():
    assert drop_repeats([("a", 1), ("b", 2), ("a", 5), ("a", 7), ("a", 12)], 5) == [("a", 1), ("b", 2), ("a", 7)]


def test_rolling_middle():
    assert rolling_middle([3, 1, None, 2, 9], 3) == [3, 1, 1, 1, 2]
    with pytest.raises(ValueError):
        rolling_middle([], 0)


def test_settle():
    assert settle([("sell", 1, 5, 10), ("sell", 2, 5, 9), ("buy", 3, 7, 10), ("change", 1, 1, 10), ("buy", 4, 7, 10)]) == [
        (3, 2, 5, 9), (3, 1, 2, 10), (4, 1, 1, 10)]


def test_assign():
    assert assign([(1, 3), (2, 4), (3, 5), (1, 5), (4, 6)]) == [1, 2, 1, 3, 2]


def test_dependents():
    assert dependents({"c": ["b", "a"], "b": ["a"], "d": []}) == {"c": 0, "b": 1, "a": 2, "d": 0}


def test_squeeze():
    assert squeeze("abcab", {("a", "b"): 2, ("b", "c"): 1, ("ab", "x"): 0}) == ["a", "bc", "ab"]


def test_common_pairs():
    assert common_pairs([["x", "y"], ["y", "z", "x"], ["z", "y"]], 2) == [("x", "y", 2), ("y", "z", 2)]
