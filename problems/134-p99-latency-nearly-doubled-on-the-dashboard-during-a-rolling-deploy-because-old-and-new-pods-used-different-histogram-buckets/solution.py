"""Merge latency histograms only on bucket boundaries every instance shares.

A release changed the latency histogram's bucket boundaries to get finer
detail below one second. During the rolling deploy, old and new pods
exported different ``le`` labels, and the dashboard summed buckets by ``le``
across pods before estimating p99. A boundary that only some pods have then
counts only those pods' requests, the merged "cumulative" counts go down as
``le`` goes up, and the p99 estimate is nonsense. This module merges on the
boundaries common to all instances (where every count is exact) and reports
the boundaries it had to drop so the mismatch is visible.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

INFINITY = math.inf

# A histogram is cumulative, like Prometheus: upper bound (le) -> number of
# observations less than or equal to that bound. The +Inf bucket is the total.
Histogram = dict[float, int]


@dataclass
class MergeResult:
    buckets: Histogram
    dropped_boundaries: list[float]


def histogram_from_observations(observations: list[float], bounds: list[float]) -> Histogram:
    """Build a cumulative histogram the way a client library would export it."""
    buckets: Histogram = {}
    for bound in sorted(bounds) + [INFINITY]:
        count = 0
        for value in observations:
            if value <= bound:
                count += 1
        buckets[bound] = count
    return buckets


def naive_merge(histograms: list[Histogram]) -> Histogram:
    """Original dashboard query: sum(rate(...)) by (le), across every pod."""
    merged: Histogram = {}
    for histogram in histograms:
        for bound, count in histogram.items():
            merged[bound] = merged.get(bound, 0) + count
    return merged


def is_cumulative(buckets: Histogram) -> bool:
    """A valid histogram never has fewer observations at a higher bound."""
    counts = [buckets[bound] for bound in sorted(buckets)]
    return all(earlier <= later for earlier, later in zip(counts, counts[1:]))


def quantile(q: float, buckets: Histogram) -> float:
    """Estimate a quantile by linear interpolation inside the bucket, like histogram_quantile.

    Assumes the buckets are cumulative; on a broken merge the answer is
    meaningless, which is exactly the bug this module prevents.
    """
    bounds = sorted(buckets)
    total = buckets[INFINITY]
    rank = q * total
    previous_bound = 0.0
    previous_count = 0
    for bound in bounds:
        count = buckets[bound]
        if count >= rank:
            if bound == INFINITY:
                # Nothing is known above the last finite bound; report that bound.
                return previous_bound
            share_of_bucket = (rank - previous_count) / max(count - previous_count, 1)
            return previous_bound + (bound - previous_bound) * share_of_bucket
        previous_bound, previous_count = bound, count
    return previous_bound


def common_boundaries(histograms: list[Histogram]) -> set[float]:
    """Bounds present in every histogram: the only places all counts are exact."""
    shared = set(histograms[0])
    for histogram in histograms[1:]:
        shared &= set(histogram)
    return shared


def safe_merge(histograms: list[Histogram]) -> MergeResult:
    """Sum only the shared bounds; list every bound that was dropped."""
    if not histograms:
        raise ValueError("nothing to merge")
    shared = common_boundaries(histograms)
    merged: Histogram = {}
    for bound in sorted(shared):
        merged[bound] = sum(histogram[bound] for histogram in histograms)
    every_bound: set[float] = set()
    for histogram in histograms:
        every_bound |= set(histogram)
    return MergeResult(merged, sorted(every_bound - shared))
