"""Scale in a worker fleet without killing jobs that are still running.

A video-transcoding fleet scaled in by terminating the newest instances (the
group used a "newest instance" termination policy). The newest instances had just picked up fresh
20-minute jobs, so every scale-in threw that work away; the jobs were retried
from scratch and customers waited twice as long. This module picks idle
workers first, then the ones whose work ends soonest, stops sending them new
jobs (draining), and only terminates a worker when it is idle or a drain
deadline has passed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

DRAIN_TIMEOUT_SECONDS = 30 * 60     # longest we wait for a draining worker


@dataclass
class Job:
    """A job running on a worker, with the time it is expected to finish."""

    job_id: str
    expected_end: float


@dataclass
class Worker:
    """One instance in the fleet."""

    worker_id: str
    launched_at: float
    jobs: list[Job] = field(default_factory=list)
    draining: bool = False
    drain_started: float | None = None

    def is_idle(self) -> bool:
        """True when no job is running on this worker."""
        return not self.jobs

    def busy_until(self) -> float:
        """When the last running job is expected to end (0 if idle)."""
        latest = 0.0
        for job in self.jobs:
            latest = max(latest, job.expected_end)
        return latest


# --- original version ----------------------------------------------------
def naive_scale_in(workers: list[Worker], count: int) -> list[str]:
    """The bug: terminate the newest instances now, whatever they are running."""
    newest_first = sorted(workers, key=lambda worker: worker.launched_at, reverse=True)
    return [worker.worker_id for worker in newest_first[:count]]


# --- fixed version -------------------------------------------------------
def scale_in_order_key(worker: Worker) -> tuple[int, float, int, str]:
    """Sort key: idle first, then whose work ends soonest, then fewest jobs."""
    idle_rank = 0 if worker.is_idle() else 1
    return (idle_rank, worker.busy_until(), len(worker.jobs), worker.worker_id)


def choose_workers_to_remove(workers: list[Worker], count: int) -> list[Worker]:
    """Pick ``count`` workers to drain, losing as little running work as possible."""
    if count < 0:
        raise ValueError("count must not be negative")
    candidates = []
    for worker in workers:
        # WHY: a worker already draining is already on its way out.
        if not worker.draining:
            candidates.append(worker)
    candidates.sort(key=scale_in_order_key)
    return candidates[:count]


def start_draining(workers: list[Worker], count: int, now: float) -> list[str]:
    """Mark the chosen workers as draining so the scheduler sends them no new jobs."""
    chosen = choose_workers_to_remove(workers, count)
    for worker in chosen:
        worker.draining = True
        worker.drain_started = now
    return [worker.worker_id for worker in chosen]


def ready_to_terminate(workers: list[Worker], now: float,
                       drain_timeout: float = DRAIN_TIMEOUT_SECONDS) -> list[str]:
    """Draining workers that are idle, or that have exceeded the drain timeout.

    WHY: the timeout stops a stuck job from keeping an instance (and its
    cost) alive forever; losing that one job is the accepted price.
    """
    ready = []
    for worker in workers:
        if not worker.draining or worker.drain_started is None:
            continue
        if worker.is_idle() or now - worker.drain_started >= drain_timeout:
            ready.append(worker.worker_id)
    return ready


def assignable_workers(workers: list[Worker]) -> list[Worker]:
    """Workers that may receive new jobs: everything not draining."""
    return [worker for worker in workers if not worker.draining]


def lost_jobs(workers: list[Worker], terminated_ids: list[str]) -> list[str]:
    """Jobs that were still running on workers terminated right now."""
    lost = []
    for worker in workers:
        if worker.worker_id in terminated_ids:
            for job in worker.jobs:
                lost.append(job.job_id)
    return lost
