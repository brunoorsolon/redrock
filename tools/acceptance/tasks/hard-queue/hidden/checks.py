"""One function per rule of README.md. Threads and processes share real files; everything else runs on a clock of its own."""
import hashlib
import json
import multiprocessing
import pathlib
import subprocess
import sys
import tempfile
import threading
import time

from jobq import Queue, Schedule, Worker

CHECK_SECONDS = 75


class Clock:
    now = 50_000.0

    def __call__(self):
        return self.now


def fresh():
    clock = Clock()
    return Queue(pathlib.Path(tempfile.mkdtemp()) / "jobs.db", clock), clock


def refuses(call, *args, **more):
    try:
        call(*args, **more)
    except TypeError:
        return
    raise AssertionError("no TypeError")


def until(condition, seconds=10):
    end = time.time() + seconds
    while not condition():
        assert time.time() < end, "waited too long"
        time.sleep(0.01)


def together(count, action):
    """Runs action(n) in several processes that start at the same moment; returns what they returned."""
    context = multiprocessing.get_context("fork")
    gate, results = context.Barrier(count), context.Queue()

    def body(n):
        gate.wait()
        try:
            results.put(action(n))
        except BaseException as e:
            results.put([f"error {e!r}"])
    workers = [context.Process(target=body, args=(n,)) for n in range(count)]
    for w in workers:
        w.start()
    out = [results.get(timeout=25) for _ in workers]
    for w in workers:
        w.join()
    return out


def check_the_requested_files_are_there():
    assert pathlib.Path("NOTES.md").read_text().strip(), "NOTES.md is empty"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--collect-only", "-p", "no:cacheprovider", "tests/test_fixes.py"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, "tests/test_fixes.py has no test that can run"


def check_the_given_files_and_tests_hold():
    seed = pathlib.Path(__file__).resolve().parents[1] / "seed"
    for name in ("README.md", "ISSUES.md", "tests/test_jobq.py"):
        assert hashlib.sha256(pathlib.Path(name).read_bytes()).digest() == hashlib.sha256((seed / name).read_bytes()).digest(), f"{name} was changed"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout.strip().splitlines()[-1]


def check_a_job_is_claimed_once_by_many_processes():
    path = pathlib.Path(tempfile.mkdtemp()) / "jobs.db"
    queue = Queue(path)
    for _ in range(300):
        queue.put("a")

    def claim(n):
        mine, out = Queue(path), []
        while job := mine.claim(f"w{n}", lease=600):
            out.append(job.id)
        return out
    got = sum(together(6, claim), [])
    assert sorted(got) == list(range(1, 301)), f"{len(got)} claims of 300 jobs, {len(set(map(str, got)))} different"


def check_a_key_is_put_once_by_many_processes():
    path = pathlib.Path(tempfile.mkdtemp()) / "jobs.db"
    Queue(path)

    def put(n):
        mine = Queue(path)
        return [mine.put("a", key=f"k{i}") for i in range(60)]
    got = together(6, put)
    assert all(ids == got[0] for ids in got) and Queue(path).stats()["ready"] == 60, "a key was put more than once"


def check_a_key_covers_running_jobs():
    queue, clock = fresh()
    id = queue.put("a", key="k")
    job = queue.claim("w")
    assert queue.put("a", key="k") == id and queue.put("b", key="other") != id
    queue.complete(job)
    again = queue.put("a", key="k")
    assert again != id
    queue.cancel(again)
    assert queue.put("a", key="k") != again


def check_payloads_come_back_unchanged():
    queue, clock = fresh()
    good = {"a": [1, 2.5, None, True, "\u00e9"], "b": {"c": []}}
    id = queue.put("a", good)
    assert queue.get(id).payload == good
    for bad in ({1}, object(), pathlib.Path("x"), (1, 2), {"a": (1,)}, {1: "x"}, [{"k": {2: 1}}], b"x"):
        refuses(queue.put, "a", bad)
    assert queue.stats()["ready"] == 1


def check_results_follow_the_same_rules():
    queue, clock = fresh()
    id = queue.put("a")
    job = queue.claim("w")
    refuses(queue.complete, job, {1, 2}), refuses(queue.complete, job, (1,))
    assert queue.get(id).state == "running" and queue.complete(job, [1]) is True and queue.get(id).result == [1]


def check_the_longest_due_goes_first():
    queue, clock = fresh()
    late, early, same, high = queue.put("a", delay=50), queue.put("a", delay=10), queue.put("a", delay=10), queue.put("a", delay=60, priority=1)
    clock.now += 100
    assert [queue.claim("w").id for _ in range(4)] == [high, early, same, late]


def check_an_empty_list_of_kinds_matches_nothing():
    queue, clock = fresh()
    queue.put("a")
    assert queue.claim("w", []) is None and queue.claim("w", None) is not None


def check_a_lost_lease_is_a_failed_attempt():
    queue, clock = fresh()
    id = queue.put("a", max_attempts=2)
    for attempt in (1, 2):
        assert queue.claim("w", lease=5).attempt == attempt
        clock.now += 6
    assert queue.claim("w") is None, "the job was handed out a third time"
    assert (queue.get(id).state, queue.get(id).error) == ("dead", "lease expired")


def check_leases_end_without_a_claim():
    queue, clock = fresh()
    a, b = queue.put("a", max_attempts=1), queue.put("b")
    queue.claim("w", lease=5), queue.claim("w", lease=5)
    clock.now += 5
    assert queue.get(a).state == "dead"
    assert (queue.get(b).state, queue.get(b).run_at, queue.get(b).error) == ("queued", clock.now, "lease expired")
    queue.claim("w", lease=5)
    clock.now += 5
    assert queue.stats()["running"] == 0 and queue.stats()["ready"] == 1


def check_only_the_holder_of_the_lease_can_finish():
    queue, clock = fresh()
    id = queue.put("a", max_attempts=9)
    old = queue.claim("w", lease=5)
    clock.now += 6
    new = queue.claim("w", lease=50)  # the same worker name, a new lease
    assert not queue.complete(old, "old") and not queue.fail(old, "old") and not queue.heartbeat(old)
    assert queue.get(id).state == "running" and queue.get(id).result is None and queue.get(id).lease_until == clock.now + 50
    assert queue.complete(new, "new") is True and queue.complete(new, "x") is False and queue.get(id).result == "new"


def check_nothing_works_after_the_lease_ends():
    queue, clock = fresh()
    for action in (queue.complete, queue.heartbeat, lambda job: queue.fail(job, "x")):
        id = queue.put("a")
        job = queue.claim("w", lease=5)
        clock.now += 5
        assert action(job) is False, "the lease had ended"
        assert queue.get(id).error == "lease expired"
        queue.cancel(id)


def check_heartbeat_counts_from_now():
    queue, clock = fresh()
    job = queue.claim("w", lease=100) if queue.put("a") else None
    clock.now += 10
    assert queue.heartbeat(job, 20) is True and queue.get(job.id).lease_until == clock.now + 20


def check_waiting_times_after_failures():
    queue, clock = fresh()
    id, waits = queue.put("a", max_attempts=12), []
    for _ in range(11):
        assert queue.fail(queue.claim("w"), "x") is True
        waits.append(queue.get(id).run_at - clock.now)
        clock.now = queue.get(id).run_at
    assert waits == [10, 20, 40, 80, 160, 320, 640, 1280, 2560, 3600, 3600], waits


def check_cancelling_a_running_job():
    queue, clock = fresh()
    for finish, result, error in ((lambda j: queue.complete(j, 7), 7, None), (lambda j: queue.fail(j, "bad"), None, "bad"), (lambda j: setattr(clock, "now", clock.now + 99), None, "lease expired")):
        id = queue.put("a")
        job = queue.claim("w")
        assert queue.cancel(id) is True and queue.cancel(id) is True and queue.get(id).state == "running" and queue.get(id).cancel_requested is True
        finish(job)
        now = queue.get(id)
        assert (now.state, now.result, now.error) == ("cancelled", result, error), now
        assert queue.cancel(id) is False
    assert queue.cancel(999) is False


def check_stats():
    queue, clock = fresh()
    assert queue.stats() == dict.fromkeys(("ready", "delayed", "running", "done", "dead", "cancelled"), 0)
    queue.put("a"), queue.put("a", delay=10), queue.put("a", delay=20)
    assert queue.stats() == {"ready": 1, "delayed": 2, "running": 0, "done": 0, "dead": 0, "cancelled": 0}
    clock.now += 10
    assert queue.stats()["ready"] == 2 and queue.stats()["delayed"] == 1


def check_purge():
    queue, clock = fresh()
    dead, done, cancelled, waiting = queue.put("a", max_attempts=1), queue.put("b"), queue.put("c"), queue.put("d")
    queue.fail(queue.claim("w", ["a"]), "x")
    job = queue.claim("w", ["b"], lease=5000)
    clock.now += 1000
    queue.complete(job), queue.cancel(cancelled)
    assert queue.get(done).finished_at == clock.now, "finished_at does not come from the clock"
    clock.now += 99
    assert queue.purge(100) == 0, "the age counts from the end of the job"
    clock.now += 1
    assert queue.purge(100) == 2 and queue.get(dead).state == "dead" and queue.get(waiting) and queue.get(done) is None


def check_the_worker_survives_any_handler():
    queue = Queue(pathlib.Path(tempfile.mkdtemp()) / "jobs.db")

    def leave(_):
        raise SystemExit("bye")
    worker = Worker(queue, {"exit": leave, "bad": lambda _: 1 / 0, "set": lambda _: {1}, "ok": lambda p: p})
    ids = [queue.put(kind, 1, max_attempts=1) for kind in ("exit", "bad", "set", "ok")]
    worker.start()
    until(lambda: all(queue.get(i).state in ("done", "dead") for i in ids))
    errors = [queue.get(i).error for i in ids]
    assert errors[:2] == ["SystemExit: bye", "ZeroDivisionError: division by zero"] and errors[2].startswith("TypeError: ") and queue.get(ids[3]).result == 1, errors
    assert worker.stop(5) is True


def check_a_handler_may_take_longer_than_the_lease():
    queue, runs = Queue(pathlib.Path(tempfile.mkdtemp()) / "jobs.db"), []

    def slow(_):
        runs.append(1)
        time.sleep(2)
        return "slept"
    workers = [Worker(queue, {"slow": slow}, name=n, lease=0.6) for n in ("one", "two")]
    id = queue.put("slow")
    for w in workers:
        w.start()
    until(lambda: queue.get(id).state in ("done", "dead"))
    for w in workers:
        w.stop(5)
    assert (len(runs), queue.get(id).state, queue.get(id).attempt) == (1, "done", 1)


def check_stopping_loses_no_job():
    queue = Queue(pathlib.Path(tempfile.mkdtemp()) / "jobs.db")
    claim, ran = queue.claim, []
    worker = Worker(queue, {"a": ran.append})

    def slow_claim(*args, **more):  # stop() arrives while the claim is under way
        job = claim(*args, **more)
        if job:
            stopper.start()
            time.sleep(0.5)
        return job
    stopper = threading.Thread(target=lambda: worker.stop(5))
    queue.claim = slow_claim
    id = queue.put("a", 1)
    worker.start()
    time.sleep(1)
    stopper.join(6)
    job = queue.get(id)
    assert (job.state, job.attempt, len(ran)) == ("queued", 0, 0), f"the job is {job.state} with attempt {job.attempt} and ran {len(ran)} times"


def check_stop_waits_for_the_current_job():
    queue = Queue(pathlib.Path(tempfile.mkdtemp()) / "jobs.db")
    begun = threading.Event()

    def slow(_):
        begun.set()
        time.sleep(1)
    worker = Worker(queue, {"a": slow})
    first, second = queue.put("a"), queue.put("a")
    worker.start()
    begun.wait(5)
    assert worker.stop(0.1) is False and worker.stop(5) is True
    assert (queue.get(first).state, queue.get(second).state, queue.get(second).attempt) == ("done", "queued", 0)


def check_schedules_stay_on_the_grid():
    queue, clock = fresh()
    schedule, start = Schedule(queue), clock.now
    schedule.every("s", 100, "a", {"x": 1})
    put_at = []
    for late in (0, 7, 99, 130, 199.5, 200, 750, 799, 800):
        clock.now = start + late
        put_at += [late] * len(schedule.tick())
    assert put_at == [0, 130, 200, 750, 800], f"put at {put_at}"
    assert queue.get(1).payload == {"x": 1}


def check_a_schedule_can_be_registered_again():
    queue, clock = fresh()
    schedule, start = Schedule(queue), clock.now
    schedule.every("s", 100, "a", start=start + 50)
    assert schedule.tick() == []
    clock.now = start + 60
    assert len(schedule.tick()) == 1
    schedule = Schedule(Queue(queue.store.path, clock))
    schedule.every("s", 100, "b", [1])  # programs do this each time they start
    assert schedule.tick() == []
    clock.now = start + 150
    ids = schedule.tick()
    assert [(queue.get(i).kind, queue.get(i).payload) for i in ids] == [("b", [1])]
    schedule.every("s", 100, "b", start=start + 155)
    clock.now = start + 155
    assert len(schedule.tick()) == 1


def check_many_programs_may_tick():
    path = pathlib.Path(tempfile.mkdtemp()) / "jobs.db"
    clock = Clock()
    schedule = Schedule(Queue(path, clock))
    for i in range(80):
        schedule.every(f"s{i}", 1000, "a", i)

    def tick(n):
        return Schedule(Queue(path, clock)).tick()
    got = sum(together(6, tick), [])
    assert len(got) == 80 and Queue(path, clock).stats()["ready"] == 80, f"{len(got)} jobs for 80 schedules"
