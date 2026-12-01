import unittest

from solution import (Request, average_cores_used, bursty_workload, naive_limit_is_enough,
                      percentile, recommend_limit_millicores, should_alert_on_throttling,
                      simulate, throttling_ratio)

THREADS = 8
ONE_MINUTE_MS = 60_000
CURRENT_LIMIT = 2000  # millicores, the limit set during the incident


def one_minute_of_traffic():
    return bursty_workload(seed=7, seconds=60)


def run(limit_millicores):
    return simulate(one_minute_of_traffic(), THREADS, limit_millicores, ONE_MINUTE_MS)


class ReproduceProblem(unittest.TestCase):
    def test_average_cpu_is_only_about_a_third_of_the_limit(self):
        average = average_cores_used(run(CURRENT_LIMIT))
        self.assertAlmostEqual(average, 0.675, places=3)
        self.assertTrue(naive_limit_is_enough(average, CURRENT_LIMIT))

    def test_bursts_are_throttled_anyway(self):
        result = run(CURRENT_LIMIT)
        self.assertEqual((result.nr_throttled, result.nr_periods), (69, 600))

    def test_throttling_nearly_triples_p99_latency(self):
        unlimited = percentile(run(None).latencies_ms, 99)
        limited = percentile(run(CURRENT_LIMIT).latencies_ms, 99)
        self.assertEqual((unlimited, limited), (43, 117))

    def test_naive_check_even_approves_one_core_with_a_404_ms_p99(self):
        result = run(1000)
        self.assertTrue(naive_limit_is_enough(average_cores_used(result), 1000))
        self.assertEqual(percentile(result.latencies_ms, 99), 404)

    def test_a_burst_that_uses_the_quota_early_waits_for_the_next_period(self):
        # 8 threads x 30 ms = 240 ms of CPU, but the quota is 200 ms per period:
        # the quota is gone at 25 ms, and the rest only runs from 100 ms on.
        burst = [Request(0, 30) for _ in range(THREADS)]
        result = simulate(burst, THREADS, CURRENT_LIMIT, 200)
        self.assertEqual(max(result.latencies_ms), 105)
        self.assertEqual(result.cpu_ms_per_period, [200, 40])


class FixSizeLimitFromPerPeriodPeak(unittest.TestCase):
    def test_recommendation_comes_from_p99_period_demand(self):
        unlimited = run(None)
        self.assertEqual(percentile(unlimited.cpu_ms_per_period, 99), 270)
        self.assertEqual(recommend_limit_millicores(unlimited.cpu_ms_per_period), 2700)

    def test_recommended_limit_removes_throttling_and_restores_p99(self):
        result = run(2700)
        self.assertEqual(result.nr_throttled, 0)
        self.assertEqual(percentile(result.latencies_ms, 99), 43)

    def test_recommendation_rounds_up_to_a_tenth_of_a_core(self):
        self.assertEqual(recommend_limit_millicores([101]), 1100)

    def test_recommendation_is_never_zero(self):
        self.assertEqual(recommend_limit_millicores([0, 0]), 100)

    def test_throttling_alert_fires_for_the_incident(self):
        result = run(CURRENT_LIMIT)
        self.assertTrue(should_alert_on_throttling(result.nr_throttled, result.nr_periods))

    def test_throttling_alert_is_quiet_after_the_fix(self):
        result = run(2700)
        self.assertFalse(should_alert_on_throttling(result.nr_throttled, result.nr_periods))

    def test_throttling_ratio_with_no_active_periods_is_zero(self):
        self.assertEqual(throttling_ratio(0, 0), 0.0)


class InputValidation(unittest.TestCase):
    def test_more_throttled_than_total_periods_is_rejected(self):
        with self.assertRaises(ValueError):
            throttling_ratio(5, 4)

    def test_zero_threads_is_rejected(self):
        with self.assertRaises(ValueError):
            simulate([], 0, CURRENT_LIMIT, 100)

    def test_negative_limit_is_rejected(self):
        with self.assertRaises(ValueError):
            simulate([], THREADS, -1, 100)

    def test_request_without_cpu_work_is_rejected(self):
        with self.assertRaises(ValueError):
            simulate([Request(0, 0)], THREADS, CURRENT_LIMIT, 100)

    def test_percentile_of_empty_list_is_rejected(self):
        with self.assertRaises(ValueError):
            percentile([], 99)

    def test_no_traffic_means_no_periods_and_no_throttling(self):
        result = simulate([], THREADS, CURRENT_LIMIT, 1000)
        self.assertEqual((result.nr_periods, result.nr_throttled), (0, 0))


if __name__ == "__main__":
    unittest.main()
