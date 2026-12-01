"""Simulate Linux CFS CPU quota throttling and size CPU limits from per-period peaks.

A container CPU limit of 2 cores does not mean "2 cores, smoothed over time".
The kernel gives the container a quota of 200 ms of CPU per 100 ms period. A
burst of requests on 8 threads burns that quota in 25 ms, and then every thread
is frozen until the next period starts, so p99 latency jumps by up to ~75 ms per
period while average CPU still looks low. This module simulates that quota,
reports the same counters as cgroup ``cpu.stat`` (nr_periods, nr_throttled),
and recommends a limit from the p99 of per-period CPU demand instead of the
average.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

PERIOD_MS = 100                  # default CFS period (cpu.cfs_period_us = 100000)
MILLICORES_PER_CORE = 1000
LIMIT_ROUNDING_MILLICORES = 100  # recommend limits in steps of 0.1 core
THROTTLE_ALERT_RATIO = 0.05      # alert when >5% of active periods are throttled
MIN_LIMIT_MILLICORES = 10        # 1 ms of quota per 100 ms period


@dataclass(frozen=True)
class Request:
    """One API request: when it arrives and how much CPU it needs on one thread."""

    arrival_ms: int
    cpu_ms: int


@dataclass
class SimulationResult:
    """What a run produced: per-request latency plus cpu.stat-style counters."""

    latencies_ms: list[int] = field(default_factory=list)
    cpu_ms_per_period: list[int] = field(default_factory=list)
    nr_periods: int = 0        # periods in which the container had work to run
    nr_throttled: int = 0      # periods in which it ran out of quota


def validate_requests(requests: list[Request]) -> None:
    """Reject requests that would make the simulation meaningless."""
    for request in requests:
        if request.arrival_ms < 0 or request.cpu_ms <= 0:
            raise ValueError(f"invalid request {request}")


class CfsSimulator:
    """A thread pool running inside one cgroup with a CFS quota, stepped 1 ms at a time."""

    def __init__(self, threads: int, limit_millicores: int | None) -> None:
        if threads < 1:
            raise ValueError("threads must be at least 1")
        # WHY: the kernel's smallest quota is 1 ms per period, i.e. 10 millicores.
        if limit_millicores is not None and (not isinstance(limit_millicores, int)
                                             or limit_millicores < MIN_LIMIT_MILLICORES):
            raise ValueError(f"limit_millicores must be an int >= {MIN_LIMIT_MILLICORES}")
        self.threads = threads
        # Quota per period in thread-milliseconds: 2000m -> 200 ms per 100 ms period.
        self.quota_ms = None
        if limit_millicores is not None:
            self.quota_ms = limit_millicores * PERIOD_MS // MILLICORES_PER_CORE
        self.queue: list[Request] = []
        self.running: list[list] = []  # [request, cpu_ms_left], one per busy thread
        self.result = SimulationResult()
        self.quota_left = self.quota_ms
        self.period_active = False
        self.period_throttled = False

    def start_period(self) -> None:
        """Refill the quota, as the kernel does at every period boundary."""
        self.quota_left = self.quota_ms
        self.result.cpu_ms_per_period.append(0)
        self.period_active = False
        self.period_throttled = False

    def assign_idle_threads(self) -> None:
        """Hand queued requests (FIFO) to idle threads."""
        while self.queue and len(self.running) < self.threads:
            request = self.queue.pop(0)
            self.running.append([request, request.cpu_ms])

    def step(self, now: int) -> None:
        """Run one millisecond: as many busy threads as the remaining quota allows."""
        self.assign_idle_threads()
        if not self.running:
            return
        if not self.period_active:
            self.period_active = True
            self.result.nr_periods += 1
        allowed = len(self.running)
        if self.quota_left is not None:
            allowed = min(allowed, self.quota_left)
            self.quota_left -= allowed
        if allowed < len(self.running) and not self.period_throttled:
            # WHY: once the quota is spent, the whole cgroup waits for the next period.
            self.period_throttled = True
            self.result.nr_throttled += 1
        self.result.cpu_ms_per_period[-1] += allowed
        self.run_threads(allowed, now)

    def run_threads(self, allowed: int, now: int) -> None:
        """Give 1 ms of CPU to the first ``allowed`` busy threads; finish done requests."""
        for slot in self.running[:allowed]:
            slot[1] -= 1
        still_running = []
        for request, cpu_left in self.running:
            if cpu_left == 0:
                # Finished at the end of this millisecond.
                self.result.latencies_ms.append(now + 1 - request.arrival_ms)
            else:
                still_running.append([request, cpu_left])
        self.running = still_running


def simulate(requests: list[Request], threads: int, limit_millicores: int | None,
             duration_ms: int) -> SimulationResult:
    """Run requests under a CFS quota for ``duration_ms`` and return the counters.

    ``limit_millicores=None`` means no CPU limit (only the thread count caps usage).
    Requests still unfinished at the end are not counted in the latencies.
    """
    if duration_ms < 1:
        raise ValueError("duration_ms must be at least 1")
    validate_requests(requests)
    simulator = CfsSimulator(threads, limit_millicores)
    pending = sorted(requests, key=lambda request: request.arrival_ms)
    next_index = 0
    for now in range(duration_ms):
        if now % PERIOD_MS == 0:
            simulator.start_period()
        while next_index < len(pending) and pending[next_index].arrival_ms <= now:
            simulator.queue.append(pending[next_index])
            next_index += 1
        simulator.step(now)
    return simulator.result


def percentile(values: list[int], percent: float) -> int:
    """Nearest-rank percentile (the value at rank ceil(p/100 * n))."""
    if not values:
        raise ValueError("percentile of an empty list")
    if not 0 < percent <= 100:
        raise ValueError("percent must be in (0, 100]")
    ordered = sorted(values)
    rank = math.ceil(percent / 100 * len(ordered))
    return ordered[rank - 1]


def average_cores_used(result: SimulationResult) -> float:
    """Average CPU over the whole run, in cores (what a 1-minute dashboard shows)."""
    total_cpu_ms = sum(result.cpu_ms_per_period)
    return total_cpu_ms / (len(result.cpu_ms_per_period) * PERIOD_MS)


# --- original version ----------------------------------------------------
def naive_limit_is_enough(average_cores: float, limit_millicores: int) -> bool:
    """The bug: 'average CPU is below the limit, so the limit never bites'."""
    return average_cores * MILLICORES_PER_CORE < limit_millicores


# --- fixed version -------------------------------------------------------
def recommend_limit_millicores(cpu_ms_per_period: list[int], percent: float = 99) -> int:
    """Size the limit so the p99 period's CPU demand fits inside one period's quota.

    ``cpu_ms_per_period`` should come from an unthrottled measurement (no limit
    or a generous one), otherwise throttling hides the real demand.
    """
    peak_ms = percentile(cpu_ms_per_period, percent)
    needed = peak_ms * MILLICORES_PER_CORE / PERIOD_MS
    steps = math.ceil(needed / LIMIT_ROUNDING_MILLICORES)
    return max(steps, 1) * LIMIT_ROUNDING_MILLICORES


def throttling_ratio(nr_throttled: int, nr_periods: int) -> float:
    """nr_throttled / nr_periods, as in cgroup cpu.stat; 0 when nothing ran."""
    if nr_throttled < 0 or nr_periods < 0 or nr_throttled > nr_periods:
        raise ValueError("need 0 <= nr_throttled <= nr_periods")
    if nr_periods == 0:
        return 0.0
    return nr_throttled / nr_periods


def should_alert_on_throttling(nr_throttled: int, nr_periods: int,
                               threshold: float = THROTTLE_ALERT_RATIO) -> bool:
    """Alert rule: page when too many active periods hit the quota."""
    return throttling_ratio(nr_throttled, nr_periods) > threshold


def bursty_workload(seed: int, seconds: int) -> list[Request]:
    """Mostly quiet traffic with a fan-out burst in about 1 of 10 periods."""
    rng = random.Random(seed)
    requests = []
    for period in range(seconds * MILLICORES_PER_CORE // PERIOD_MS):
        start = period * PERIOD_MS
        if rng.random() < 0.1:
            # A burst: one page load fans out into many API calls at once.
            for _ in range(rng.randint(14, 18)):
                requests.append(Request(start + rng.randint(0, 2), 15))
        else:
            for _ in range(rng.randint(2, 4)):
                requests.append(Request(start + rng.randint(0, 80), 15))
    return requests
