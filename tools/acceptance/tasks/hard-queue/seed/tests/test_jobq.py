import pytest

from jobq import Queue, Schedule, Worker


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def queue(tmp_path, clock):
    return Queue(tmp_path / "jobs.db", clock)


def test_put_claim_complete(queue):
    id = queue.put("mail", {"to": "ada"})
    job = queue.claim("w1")
    assert (job.id, job.kind, job.payload, job.attempt, job.state) == (id, "mail", {"to": "ada"}, 1, "running")
    assert queue.claim("w2") is None
    assert queue.complete(job, "sent")
    assert (queue.get(id).state, queue.get(id).result) == ("done", "sent")


def test_priority(queue):
    low, high = queue.put("a"), queue.put("a", priority=5)
    assert [queue.claim("w").id, queue.claim("w").id] == [high, low]


def test_kinds(queue):
    queue.put("a")
    b = queue.put("b")
    assert queue.claim("w", ["b"]).id == b
    assert queue.claim("w", ["b"]) is None


def test_delay(queue, clock):
    id = queue.put("a", delay=60)
    assert queue.claim("w") is None
    clock.now += 60
    assert queue.claim("w").id == id


def test_failing_until_dead(queue, clock):
    id = queue.put("a", max_attempts=2)
    assert queue.fail(queue.claim("w"), "one")
    assert queue.claim("w") is None
    clock.now += 3600
    assert queue.fail(queue.claim("w"), "two")
    assert (queue.get(id).state, queue.get(id).error) == ("dead", "two")


def test_expired_lease_is_handed_out_again(queue, clock):
    id = queue.put("a")
    queue.claim("w1", lease=30)
    clock.now += 31
    assert queue.claim("w2").id == id


def test_key(queue):
    assert queue.put("a", key="k") == queue.put("a", key="k")


def test_cancel(queue):
    id = queue.put("a")
    assert queue.cancel(id)
    assert queue.get(id).state == "cancelled"
    assert not queue.cancel(id)


def test_purge(queue, clock):
    queue.put("a")
    queue.complete(queue.claim("w"))
    clock.now += 100
    assert queue.purge(50) == 1


def test_worker(tmp_path):
    queue = Queue(tmp_path / "jobs.db")
    worker = Worker(queue, {"add": sum})
    id = queue.put("add", [1, 2, 3])
    worker.start()
    for _ in range(200):
        if queue.get(id).state == "done":
            break
        worker._stop.wait(0.01)
    assert worker.stop(5)
    assert queue.get(id).result == 6


def test_schedule(queue, clock):
    schedule = Schedule(queue)
    schedule.every("hourly", 3600, "report")
    assert len(schedule.tick()) == 1
    assert schedule.tick() == []
    clock.now += 3600
    assert len(schedule.tick()) == 1
