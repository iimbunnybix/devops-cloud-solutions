"""Gate each rollout step on metrics that actually cover that step, not on a timer.

A progressive rollout moved a release from 10% to 50% to 100% of traffic, one
step per minute, checking the error rate before each step. The metrics pipeline
(scrape, aggregate, query) lags about three minutes behind real time, so every
check looked at traffic from before the step it was judging. A release with 20%
errors reached 100% of users before the first bad number ever appeared. The fix
waits at each step until the metrics pipeline has complete data for a bake
period at that step, and judges that window.
"""
from __future__ import annotations

from dataclasses import dataclass, field

ROLLOUT_STEPS = (0.10, 0.50, 1.00)   # share of traffic on the new release
STEP_SECONDS = 60                    # old rollout: advance once per minute
METRIC_DELAY_SECONDS = 180           # data for time t is queryable at t + 180
BAKE_SECONDS = 60                    # traffic to observe at each step
ERROR_RATE_THRESHOLD = 0.02          # roll back above 2% errors
BASELINE_ERROR_RATE = 0.005          # old release
TICK_SECONDS = 10                    # simulation and sampling resolution
MAX_SECONDS = 3600


@dataclass
class Service:
    """The real traffic: which share is on the new release, and how bad it is."""

    new_release_error_rate: float
    share_changes: list[tuple[int, float]] = field(default_factory=lambda: [(-10**9, 0.0)])

    def set_share(self, now: int, share: float) -> None:
        self.share_changes.append((now, share))

    def share_at(self, moment: int) -> float:
        share = 0.0
        for changed_at, new_share in self.share_changes:
            if changed_at <= moment:
                share = new_share
        return share

    def true_error_rate(self, moment: int) -> float:
        share = self.share_at(moment)
        return share * self.new_release_error_rate + (1 - share) * BASELINE_ERROR_RATE


class MetricsPipeline:
    """What monitoring can answer: only data older than the pipeline delay."""

    def __init__(self, service: Service) -> None:
        self.service = service

    def latest_complete_time(self, now: int) -> int:
        return now - METRIC_DELAY_SECONDS

    def error_rate(self, now: int) -> float:
        """The 'current' error rate a dashboard shows, which is really 3 minutes old."""
        return self.service.true_error_rate(self.latest_complete_time(now))

    def average_error_rate(self, start: int, end: int) -> float:
        """Average error rate over [start, end); caller must check the data is complete."""
        samples = [self.service.true_error_rate(moment)
                   for moment in range(start, end, TICK_SECONDS)]
        return sum(samples) / len(samples)


@dataclass
class RolloutResult:
    outcome: str            # "completed" or "rolled back"
    highest_share: float
    finished_at: int


def naive_rollout(service: Service) -> RolloutResult:
    """Original controller: advance every minute if the dashboard number looks fine."""
    metrics = MetricsPipeline(service)
    service.set_share(0, ROLLOUT_STEPS[0])
    for step_index in range(1, len(ROLLOUT_STEPS)):
        now = step_index * STEP_SECONDS
        # The bug: this number describes traffic from 3 minutes ago, i.e. from
        # before the step being judged had any effect.
        if metrics.error_rate(now) > ERROR_RATE_THRESHOLD:
            service.set_share(now, 0.0)
            return RolloutResult("rolled back", ROLLOUT_STEPS[step_index - 1], now)
        service.set_share(now, ROLLOUT_STEPS[step_index])
    return RolloutResult("completed", ROLLOUT_STEPS[-1], (len(ROLLOUT_STEPS) - 1) * STEP_SECONDS)


def wait_for_complete_data(metrics: MetricsPipeline, now: int, needed_until: int) -> int:
    """Advance time until the pipeline has complete data up to needed_until."""
    while metrics.latest_complete_time(now) < needed_until:
        now += TICK_SECONDS
        if now > MAX_SECONDS:
            raise TimeoutError("metrics never caught up; stop the rollout and page someone")
    return now


def rollout(service: Service) -> RolloutResult:
    """Advance only after judging a full bake window of data from the current step."""
    metrics = MetricsPipeline(service)
    now = 0
    highest_share = 0.0
    for share in ROLLOUT_STEPS:
        service.set_share(now, share)
        highest_share = share
        step_started = now
        window_end = step_started + BAKE_SECONDS
        now = wait_for_complete_data(metrics, now, window_end)
        if metrics.average_error_rate(step_started, window_end) > ERROR_RATE_THRESHOLD:
            service.set_share(now, 0.0)
            return RolloutResult("rolled back", highest_share, now)
    return RolloutResult("completed", highest_share, now)
