"""Autoscaling on a queue length that every worker reports.

Each worker reported the length of the shared queue, and the autoscaler added
up the reports. Two workers made a queue of 600 jobs look like 1,200. The
autoscaler started more workers, which made the sum even bigger, until the
maximum was reached. This version knows that all workers report the same
number, so it uses one value instead of the sum.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

JOBS_PER_WORKER = 100
MIN_WORKERS = 2
MAX_WORKERS = 100
# A worker that stopped may leave its last report behind; ignore old ones.
MAX_REPORT_AGE_SECONDS = 60


@dataclass(frozen=True)
class QueueReport:
    """One worker's view of the shared queue."""
    worker: str
    queue_length: int
    reported_at: float


def workers_for(queue_length: int) -> int:
    """Number of workers for a queue, kept between the minimum and the maximum."""
    needed = math.ceil(queue_length / JOBS_PER_WORKER)
    return max(MIN_WORKERS, min(MAX_WORKERS, needed))


def naive_desired_workers(reports: list[QueueReport]) -> int:
    """Original rule: add up the reports, as if each worker had its own queue."""
    total = 0
    for report in reports:
        total += report.queue_length
    return workers_for(total)


def current_queue_length(reports: list[QueueReport], now: float) -> int | None:
    """Length of the one shared queue, or None if nobody reported recently.

    Reports differ slightly because they are taken at different moments. The
    largest one is used, so we rather start one worker too many than too few.
    """
    recent_lengths = []
    for report in reports:
        if now - report.reported_at <= MAX_REPORT_AGE_SECONDS:
            recent_lengths.append(report.queue_length)
    if not recent_lengths:
        return None
    return max(recent_lengths)


def desired_workers(reports: list[QueueReport], now: float, current_workers: int) -> int:
    """Fixed rule: one queue gives one number, however many workers report it."""
    queue_length = current_queue_length(reports, now)
    if queue_length is None:
        # No data is not the same as an empty queue, so change nothing.
        return current_workers
    return workers_for(queue_length)
