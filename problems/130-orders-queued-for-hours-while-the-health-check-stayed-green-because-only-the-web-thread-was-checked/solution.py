"""Report a pod unhealthy when its background worker has died, not just its web server.

An order-export service runs a small web server and, in the same process, a
background thread that consumes jobs from a queue. When one malformed job made
the consumer thread crash, the web server kept answering /healthz with 200, so
the orchestrator never restarted the pod and jobs piled up for hours. Here the
worker records a heartbeat on every loop (also when the queue is empty), and the
health check fails when the worker is gone or its heartbeat is too old.
"""
from __future__ import annotations

from collections import deque

HEARTBEAT_MAX_AGE_SECONDS = 60.0
IDLE_POLL_SECONDS = 5.0
PROBE_PERIOD_SECONDS = 10
PROBE_FAILURES_BEFORE_RESTART = 3  # like Kubernetes' default failureThreshold


class FakeClock:
    """Manually advanced clock so tests never sleep."""

    def __init__(self) -> None:
        self.now = 0.0

    def advance(self, seconds: float) -> None:
        self.now += seconds


class QueueWorker:
    """The background consumer. step() is one iteration of its loop.

    A job is a number of seconds of work, or None for a malformed message that
    raises. An uncaught exception ends a real thread; here it sets alive=False.
    """

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.queue: deque[float | None] = deque()
        self.alive = True
        self.processed = 0
        self.last_heartbeat = clock.now

    def step(self) -> None:
        """Take one job (or wait for one) and record a heartbeat afterwards."""
        if not self.alive:
            return
        if not self.queue:
            # Heartbeat while idle too, otherwise a quiet night looks like a dead worker.
            self.clock.advance(IDLE_POLL_SECONDS)
            self.last_heartbeat = self.clock.now
            return
        job = self.queue.popleft()
        if job is None:
            self.alive = False  # the thread died on an unhandled exception
            return
        self.clock.advance(job)
        self.processed += 1
        self.last_heartbeat = self.clock.now


def naive_health(worker: QueueWorker) -> bool:
    """Original /healthz: if the web server can answer, the pod is 'healthy'."""
    return True


def health(worker: QueueWorker, now: float) -> bool:
    """Healthy only if the worker is running and has looped recently."""
    if not worker.alive:
        return False
    heartbeat_age = now - worker.last_heartbeat
    return heartbeat_age <= HEARTBEAT_MAX_AGE_SECONDS


class Orchestrator:
    """Probes on a period and restarts after several failures in a row."""

    def __init__(self) -> None:
        self.consecutive_failures = 0
        self.restarts = 0

    def probe(self, is_healthy: bool) -> bool:
        """Record one probe result; return True if the pod should be restarted now."""
        if is_healthy:
            self.consecutive_failures = 0
            return False
        self.consecutive_failures += 1
        if self.consecutive_failures >= PROBE_FAILURES_BEFORE_RESTART:
            self.consecutive_failures = 0
            self.restarts += 1
            return True
        return False


def run_shift(jobs: list[float | None], seconds: int, use_heartbeat: bool) -> tuple[int, int]:
    """Simulate a pod for `seconds`; return (jobs left in queue, restarts).

    On restart the crashing message is assumed to go to a dead-letter queue
    (as the consumer's retry policy would), and a fresh worker continues.
    """
    clock = FakeClock()
    worker = QueueWorker(clock)
    worker.queue.extend(jobs)
    orchestrator = Orchestrator()
    next_probe = PROBE_PERIOD_SECONDS
    while clock.now < seconds:
        if worker.alive:
            worker.step()
        else:
            clock.advance(1)  # a dead thread does nothing; time still passes
        while next_probe <= clock.now:
            check = health(worker, clock.now) if use_heartbeat else naive_health(worker)
            if orchestrator.probe(check):
                remaining = worker.queue
                worker = QueueWorker(clock)
                worker.queue = remaining
            next_probe += PROBE_PERIOD_SECONDS
    return len(worker.queue), orchestrator.restarts
