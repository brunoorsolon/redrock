"""A thread that runs handlers."""
import threading


class Worker:
    def __init__(self, queue, handlers, name=None, lease=30, idle=0.05):
        self.queue, self.handlers, self.lease, self.idle = queue, handlers, lease, idle
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name=name or "worker", daemon=True)
        self.name = name or f"worker-{id(self)}"

    def start(self):
        self._thread.start()

    def stop(self, timeout=None):
        self._stop.set()
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def _loop(self):
        while not self._stop.is_set():
            job = self.queue.claim(self.name, list(self.handlers), self.lease)
            if job is None:
                self._stop.wait(self.idle)
            elif not self._stop.is_set():
                self._run(job)

    def _run(self, job):
        finished = threading.Event()
        renewer = threading.Thread(target=self._renew, args=(job, finished), daemon=True)
        renewer.start()
        try:
            self.queue.complete(job, self.handlers[job.kind](job.payload))
        except Exception as error:
            self.queue.fail(job, str(error))
        finally:
            finished.set()
            renewer.join()

    def _renew(self, job, finished):
        while not finished.wait(self.lease):
            if not self.queue.heartbeat(job, self.lease):
                return
