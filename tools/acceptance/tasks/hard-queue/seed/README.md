# jobq

A job queue in one SQLite file. Any number of threads and processes on the same machine may use the same file at the same time.

```python
from jobq import Queue, Worker

queue = Queue("jobs.db")
queue.put("mail", {"to": "ada"})
worker = Worker(queue, {"mail": send_mail})
worker.start()
...
worker.stop()
```

`Queue(path, clock=time.time)`: all times are seconds, and every time the queue uses comes from `clock`.

## States

| State | Meaning |
| --- | --- |
| `queued` | waits to be claimed, now or at a later time |
| `running` | claimed by a worker that holds a lease |
| `done` | finished with a result |
| `dead` | failed as often as it was allowed to |
| `cancelled` | cancelled |

The last three are final: a job never leaves them.

## put(kind, payload=None, *, priority=0, delay=0, key=None, max_attempts=3)

Adds a job and returns its id. The job is due `delay` seconds from now.

- The payload is stored as JSON and the handler gets exactly what was put in. A payload that JSON cannot hold raises `TypeError`, and a payload that would come back different, such as one with a tuple or with keys that are not strings, raises `TypeError` too. Then no job is added.
- With a `key`, there is at most one unfinished (`queued` or `running`) job with that key. If there is one, `put` adds nothing and returns the id of that job. This also holds when many threads and processes put the same key at once.

## claim(worker, kinds=None, lease=30)

Hands a due job to `worker` and returns it as a `Job`, or returns `None` if there is nothing to do. `kinds` limits it to these kinds; an empty list matches nothing.

- A job is handed to one worker only, however many ask at the same time.
- The highest `priority` goes first. Among equal priorities, the job that has been due the longest goes first, then the lowest id.
- Each claim counts as one attempt (`job.attempt` starts at 1).
- If a worker does not finish, or renew its lease, before the lease ends, the job is lost to it. That counts as a failed attempt with the error `lease expired`, and the rules of `fail` apply, except that there is no waiting time: the job is due at once. A job that has used all its attempts becomes `dead` and is not handed out again. `claim` looks after expired leases of all kinds before it chooses, and so do `stats` and `get`.

## heartbeat(job, lease=30), complete(job, result=None), fail(job, error)

These work only for the worker that holds the lease. If the lease has ended, or the job has been handed to someone else or is final, they change nothing and return `False`, otherwise `True`. A lease ends at the moment `clock()` reaches its end.

- `heartbeat` makes the lease end `lease` seconds from now, even if that is earlier than before.
- `complete` stores the result, under the same JSON rules as a payload. If the result breaks them, `complete` raises `TypeError` and the job stays as it was.
- `fail` stores the error. If there are attempts left, the job is queued again and is due after a wait of 10 seconds after the first attempt, 20 after the second, 40 after the third, and so on, but never more than 3,600. Otherwise the job is `dead`.

## cancel(id)

- A queued job becomes `cancelled` at once.
- A running job is only marked. Its worker can see that in `get(id).cancel_requested` and goes on until it finishes. When it calls `complete` or `fail`, or its lease expires, the job becomes `cancelled`, whatever the outcome; the result or error is still stored.
- Returns `True` if the job was cancelled or marked, and `False` if it is final or does not exist. Cancelling a marked job again returns `True`.

## get(id), stats(), purge(age)

- `get` returns the job as it is now, or `None`.
- `stats` returns the number of jobs as `{"ready", "delayed", "running", "done", "dead", "cancelled"}`. `ready` are the queued jobs that are due and `delayed` the ones that are not due yet. Every key is always there.
- `purge` deletes `done` and `cancelled` jobs that reached that state at least `age` seconds ago and returns how many it deleted. `dead` jobs stay, because people look at them.

## Worker(queue, handlers, name=None, lease=30, idle=0.05)

A thread that claims jobs of the kinds in `handlers` and calls `handlers[kind](payload)`.

- What the handler returns is the result. If the handler raises anything at all, `SystemExit` included, or returns something that cannot be stored, the job fails with the error `<type name>: <message>`, and the worker goes on with the next job.
- While a handler runs, the worker renews the lease in time, so that a handler may take longer than the lease.
- `stop(timeout=None)` lets the current job finish and be stored, starts no other job, and returns `True` once the thread has ended or `False` if it did not end within `timeout`. A job that was claimed but not started is never lost and does not use up an attempt.

## Schedule(queue)

`every(name, seconds, kind, payload=None, start=None)` registers a job that repeats: the first time at `start` (now, if left out) and then every `seconds` after `start`. Registering the same name again replaces the interval, kind and payload, and starts anew only if `start` is given.

`tick()` puts the jobs that are due and returns their ids. The times stay on the grid `start + n * seconds`, however late `tick` is called. If several times were missed, the job is put only once for all of them. Several programs may call `tick` at the same time, and each time is still put only once. Schedules survive a restart, because they are in the file.
