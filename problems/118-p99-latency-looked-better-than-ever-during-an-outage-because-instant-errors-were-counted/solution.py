"""Latency percentiles that are not flattered by instant errors.

The latency dashboard and alert used the p99 of ALL requests. During a
database slowdown a circuit breaker opened and failed most requests in about
2 ms. Those instant errors filled the bottom of the distribution, so the p99
went DOWN while the requests that did succeed were about three times slower than
usual, and the latency alert stayed quiet. This version measures latency only
over successful requests, reports failed requests as an error rate (with their
own latency shown separately), and pages if either signal is bad.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

LATENCY_PAGE_THRESHOLD_MS = 1000.0
ERROR_RATIO_PAGE_THRESHOLD = 0.05
PERCENTILE = 99.0
FAST_FAIL_MS = 2.0
TAIL_FRACTION = 0.03


@dataclass(frozen=True)
class Request:
    duration_ms: float
    status: int

    @property
    def succeeded(self) -> bool:
        # 5xx are server failures; 4xx are the client's fault and count as served.
        return self.status < 500


def percentile(values: list[float], percent: float) -> float:
    """Nearest-rank percentile: the smallest value with `percent`% of values at or below it."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = math.ceil(percent / 100 * len(ordered))
    return ordered[max(rank, 1) - 1]


def naive_p99(requests: list[Request]) -> float:
    """Original metric: p99 over every request, failed or not."""
    return percentile([request.duration_ms for request in requests], PERCENTILE)


def naive_should_page(requests: list[Request]) -> bool:
    """Original alert: latency only."""
    return naive_p99(requests) > LATENCY_PAGE_THRESHOLD_MS


@dataclass
class LatencyReport:
    success_p99_ms: float | None
    error_p99_ms: float | None
    error_ratio: float


def latency_report(requests: list[Request]) -> LatencyReport:
    """Split requests by outcome so errors can neither hide nor fake slowness."""
    success_times = [request.duration_ms for request in requests if request.succeeded]
    error_times = [request.duration_ms for request in requests if not request.succeeded]
    success_p99 = percentile(success_times, PERCENTILE) if success_times else None
    error_p99 = percentile(error_times, PERCENTILE) if error_times else None
    error_ratio = len(error_times) / len(requests) if requests else 0.0
    return LatencyReport(success_p99, error_p99, error_ratio)


def should_page(requests: list[Request]) -> bool:
    """Page if successful requests are slow OR too many requests fail."""
    report = latency_report(requests)
    if report.error_ratio > ERROR_RATIO_PAGE_THRESHOLD:
        return True
    return report.success_p99_ms is not None and report.success_p99_ms > LATENCY_PAGE_THRESHOLD_MS


def successful_latency(rng: random.Random, slowdown: float) -> float:
    """Typical request 80-200 ms, a 3% tail at 400-900 ms, all times `slowdown`."""
    if rng.random() < TAIL_FRACTION:
        return rng.uniform(400, 900) * slowdown
    return rng.uniform(80, 200) * slowdown


def simulate_traffic(rng: random.Random, request_count: int, fast_fail_ratio: float,
                     slowdown: float) -> list[Request]:
    """Requests where `fast_fail_ratio` fail instantly with 503 and the rest succeed."""
    requests = []
    for _ in range(request_count):
        if rng.random() < fast_fail_ratio:
            requests.append(Request(FAST_FAIL_MS, 503))
        else:
            requests.append(Request(successful_latency(rng, slowdown), 200))
    return requests
