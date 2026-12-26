import math
import random
import unittest

from solution import (INFINITY, MergeResult, histogram_from_observations, is_cumulative,
                      naive_merge, quantile, safe_merge)

OLD_BOUNDS = [0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
NEW_BOUNDS = [0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0]
REQUESTS_PER_POD = 5000
OLD_PODS = 3
NEW_PODS = 3


def pod_latencies(seed: int) -> list[float]:
    """Mostly 20-300 ms, with a 2% tail up to 900 ms; same distribution on every pod."""
    rng = random.Random(seed)
    latencies = []
    for _ in range(REQUESTS_PER_POD):
        if rng.random() < 0.02:
            latencies.append(rng.uniform(0.3, 0.9))
        else:
            latencies.append(rng.uniform(0.02, 0.3))
    return latencies


def mid_rollout_fleet() -> tuple[list[dict], list[float]]:
    """3 old pods and 3 new pods, plus every raw latency for the exact answer."""
    histograms, every_latency = [], []
    for pod in range(OLD_PODS + NEW_PODS):
        latencies = pod_latencies(seed=pod)
        bounds = OLD_BOUNDS if pod < OLD_PODS else NEW_BOUNDS
        histograms.append(histogram_from_observations(latencies, bounds))
        every_latency.extend(latencies)
    return histograms, every_latency


def exact_quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[math.ceil(q * len(ordered)) - 1]


class ReproduceProblem(unittest.TestCase):
    def setUp(self):
        self.histograms, self.latencies = mid_rollout_fleet()

    def test_real_p99_is_well_under_a_second(self):
        self.assertAlmostEqual(exact_quantile(self.latencies, 0.99), 0.553, places=3)

    def test_naive_merge_is_not_cumulative(self):
        merged = naive_merge(self.histograms)
        self.assertFalse(is_cumulative(merged))
        # le=0.5 is exported by every pod, le=0.75 only by the new half of the fleet.
        self.assertEqual(merged[0.5], 29643)
        self.assertEqual(merged[0.75], 14941)

    def test_naive_p99_nearly_doubles(self):
        p99 = quantile(0.99, naive_merge(self.histograms))
        self.assertAlmostEqual(p99, 0.995, places=3)

    def test_naive_median_nearly_doubles_too(self):
        self.assertAlmostEqual(exact_quantile(self.latencies, 0.5), 0.162, places=3)
        self.assertAlmostEqual(quantile(0.5, naive_merge(self.histograms)), 0.303, places=3)


class FixMergesOnSharedBoundaries(unittest.TestCase):
    def setUp(self):
        self.histograms, self.latencies = mid_rollout_fleet()

    def test_merged_histogram_is_cumulative(self):
        self.assertTrue(is_cumulative(safe_merge(self.histograms).buckets))

    def test_only_shared_boundaries_are_kept(self):
        self.assertEqual(sorted(safe_merge(self.histograms).buckets), [0.1, 0.5, 1.0, INFINITY])

    def test_dropped_boundaries_are_reported(self):
        self.assertEqual(safe_merge(self.histograms).dropped_boundaries,
                         [0.05, 0.2, 0.25, 0.3, 0.75, 2.5, 5.0, 10.0])

    def test_p99_lands_in_the_right_bucket(self):
        p99 = quantile(0.99, safe_merge(self.histograms).buckets)
        self.assertAlmostEqual(p99, 0.580, places=3)
        # Coarser buckets blur the estimate, but it stays in the same 0.5-1.0 s
        # bucket as the exact answer (0.553).
        self.assertTrue(0.5 < p99 <= 1.0)

    def test_total_request_count_is_preserved(self):
        merged = safe_merge(self.histograms).buckets
        self.assertEqual(merged[INFINITY], (OLD_PODS + NEW_PODS) * REQUESTS_PER_POD)

    def test_identical_bucket_layouts_lose_nothing(self):
        same = [histogram_from_observations(pod_latencies(seed), NEW_BOUNDS) for seed in range(2)]
        result = safe_merge(same)
        self.assertEqual(result.dropped_boundaries, [])
        self.assertEqual(result.buckets, naive_merge(same))

    def test_empty_input_is_rejected(self):
        with self.assertRaises(ValueError):
            safe_merge([])


if __name__ == "__main__":
    unittest.main()
