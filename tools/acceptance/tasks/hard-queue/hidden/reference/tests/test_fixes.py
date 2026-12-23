from jobq import Queue


def test_stats_have_every_key(tmp_path):
    assert set(Queue(tmp_path / "jobs.db").stats()) == {"ready", "delayed", "running", "done", "dead", "cancelled"}
