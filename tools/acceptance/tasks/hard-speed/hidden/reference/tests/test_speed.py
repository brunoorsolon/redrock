from feed import stream


def test_nothing_in_nothing_out():
    assert list(stream.drop_repeats([], 5)) == []
