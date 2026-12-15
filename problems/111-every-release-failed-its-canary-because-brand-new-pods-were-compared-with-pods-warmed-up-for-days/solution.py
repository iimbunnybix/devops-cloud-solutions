"""Compare a canary with a baseline that started at the same moment.

An automated canary gate compared new pods with the production fleet. The
fleet had been running for days with full caches, while the canary had just
started with empty ones, so even a release with no changes looked slower and
was rolled back. Here the gate also starts a few fresh pods of the CURRENT
version and compares the canary with those, so the version is the only
difference left. It refuses to judge groups that did not start together.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

WARM_LATENCY_MS = 80.0
# Extra latency right after start, while caches are still empty.
COLD_START_PENALTY_MS = 60.0
# The penalty shrinks to about 37% of its size every 10 minutes.
WARM_UP_MINUTES = 10.0
NOISE_MS = 5.0

ANALYSIS_MINUTES = 15
# Roll back when the canary's mean latency is more than 10% above the baseline's.
MAX_LATENCY_RATIO = 1.10
MAX_START_DIFFERENCE_MINUTES = 1.0


@dataclass(frozen=True)
class PodGroup:
    """Pods of one version that were started together."""
    version_slowdown: float  # 1.0 = same speed as today's version, 1.3 = 30% slower
    started_at_minute: float


@dataclass(frozen=True)
class Verdict:
    promote: bool
    latency_ratio: float


class UnfairComparison(Exception):
    """The two groups differ in more than their version."""


def expected_latency_ms(group: PodGroup, minute: float) -> float:
    """Latency model: warm latency plus a cold-start penalty that fades with pod age."""
    age = minute - group.started_at_minute
    cold_penalty = COLD_START_PENALTY_MS * math.exp(-age / WARM_UP_MINUTES)
    return (WARM_LATENCY_MS + cold_penalty) * group.version_slowdown


def mean_latency_ms(group: PodGroup, start_minute: int, rng: random.Random) -> float:
    """Average of one noisy latency sample per minute over the analysis window."""
    samples = []
    for minute in range(start_minute, start_minute + ANALYSIS_MINUTES):
        samples.append(expected_latency_ms(group, minute) + rng.gauss(0, NOISE_MS))
    return sum(samples) / len(samples)


def compare(canary: PodGroup, baseline: PodGroup, start_minute: int,
            rng: random.Random) -> Verdict:
    """Promote only if the canary is not clearly slower than the baseline."""
    canary_latency = mean_latency_ms(canary, start_minute, rng)
    baseline_latency = mean_latency_ms(baseline, start_minute, rng)
    ratio = canary_latency / baseline_latency
    return Verdict(ratio <= MAX_LATENCY_RATIO, ratio)


def naive_canary_gate(new_version_slowdown: float, fleet: PodGroup, now_minute: int,
                      rng: random.Random) -> Verdict:
    """Original gate: fresh canary pods against the long-running production fleet."""
    canary = PodGroup(new_version_slowdown, started_at_minute=now_minute)
    return compare(canary, fleet, now_minute, rng)


def check_started_together(canary: PodGroup, baseline: PodGroup) -> None:
    """Pod age changes latency, so groups of different ages must not be compared."""
    difference = abs(canary.started_at_minute - baseline.started_at_minute)
    if difference > MAX_START_DIFFERENCE_MINUTES:
        raise UnfairComparison(f"pods started {difference:.0f} minutes apart")


def compare_fairly(canary: PodGroup, baseline: PodGroup, start_minute: int,
                   rng: random.Random) -> Verdict:
    """Compare only groups of the same age."""
    check_started_together(canary, baseline)
    return compare(canary, baseline, start_minute, rng)


def canary_gate(new_version_slowdown: float, fleet: PodGroup, now_minute: int,
                rng: random.Random) -> Verdict:
    """Fixed gate: start fresh pods of the new AND the current version, then compare."""
    canary = PodGroup(new_version_slowdown, started_at_minute=now_minute)
    fresh_baseline = PodGroup(fleet.version_slowdown, started_at_minute=now_minute)
    return compare_fairly(canary, fresh_baseline, now_minute, rng)
