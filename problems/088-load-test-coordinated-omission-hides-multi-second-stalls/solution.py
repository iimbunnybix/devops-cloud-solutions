"""Load-test latency measured from the intended send time, not the actual one.

The release load test sends one request every 10 ms on a connection and
waits for each response before sending the next. During a 2-second server
stall the generator itself is stuck, so it simply does not send the ~200
requests it was supposed to send; afterwards it records one slow sample and
carries on. The report showed p99 = 5 ms and the release shipped, while real
users (who do not wait for each other) saw multi-second latencies.

This is "coordinated omission": the measuring tool slows down in step with
the system and omits exactly the bad samples. The fix measures each
request's latency from when it SHOULD have been sent (as wrk2 and
HdrHistogram's corrected recording do) and reports how far the generator
fell behind its schedule.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

SERVICE_TIME_MS = 5.0
SEND_INTERVAL_MS = 10.0           # 100 requests per second
TEST_DURATION_MS = 60_000.0


@dataclass(frozen=True)
class Stall:
    """A window in which the server processes nothing (GC pause, failover)."""

    start_ms: float
    end_ms: float


@dataclass(frozen=True)
class Sample:
    intended_send_ms: float
    actual_send_ms: float
    completed_ms: float


def service_start(arrival_ms: float, server_free_ms: float, stall: Stall | None) -> float:
    """When the server starts on a request: after the previous one and any stall."""
    start = max(arrival_ms, server_free_ms)
    if stall is not None and stall.start_ms <= start < stall.end_ms:
        start = stall.end_ms
    return start


def run_closed_loop_test(stall: Stall | None) -> list[Sample]:
    """One connection: send on schedule, but never before the last reply arrived."""
    samples = []
    previous_completion = 0.0
    request_count = int(TEST_DURATION_MS / SEND_INTERVAL_MS)
    for index in range(request_count):
        intended = index * SEND_INTERVAL_MS
        # The generator is blocked waiting for the previous response, so a
        # slow reply silently delays every later send.
        actual = max(intended, previous_completion)
        completed = service_start(actual, previous_completion, stall) + SERVICE_TIME_MS
        samples.append(Sample(intended, actual, completed))
        previous_completion = completed
    return samples


def percentile(values: list[float], percent: float) -> float:
    """Nearest-rank percentile (no interpolation), as most load tools report."""
    if not values:
        raise ValueError("no samples")
    ordered = sorted(values)
    rank = max(1, math.ceil(percent / 100 * len(ordered)))
    return ordered[rank - 1]


def naive_latencies(samples: list[Sample]) -> list[float]:
    """Original report: response time measured from the actual send."""
    return [sample.completed_ms - sample.actual_send_ms for sample in samples]


def corrected_latencies(samples: list[Sample]) -> list[float]:
    """Fixed report: latency a user arriving on schedule would have seen."""
    return [sample.completed_ms - sample.intended_send_ms for sample in samples]


def schedule_lag_report(samples: list[Sample], tolerance_ms: float = SEND_INTERVAL_MS) -> dict[str, float]:
    """How many requests went out late, and the worst lag.

    A generator that falls behind its schedule is no longer applying the
    load it claims; a report should say so instead of hiding it.
    """
    late = 0
    worst_lag = 0.0
    for sample in samples:
        lag = sample.actual_send_ms - sample.intended_send_ms
        if lag > tolerance_ms:
            late += 1
        worst_lag = max(worst_lag, lag)
    return {"late_requests": late, "worst_lag_ms": worst_lag}
