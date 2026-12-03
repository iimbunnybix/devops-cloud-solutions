import unittest

from solution import (SERVICE_TIME_MS, Sample, Stall, corrected_latencies, naive_latencies,
                      percentile, run_closed_loop_test, schedule_lag_report)

# A 2-second GC pause halfway through the 60-second test.
GC_PAUSE = Stall(start_ms=30_000, end_ms=32_000)
SLOW_MS = 1_000


def count_slower_than(latencies: list[float], threshold_ms: float) -> int:
    return sum(1 for latency in latencies if latency > threshold_ms)


class ReproduceProblem(unittest.TestCase):
    def setUp(self):
        self.samples = run_closed_loop_test(GC_PAUSE)

    def test_naive_p99_hides_the_stall_completely(self):
        latencies = naive_latencies(self.samples)
        self.assertEqual(percentile(latencies, 99), 5.0)
        self.assertEqual(percentile(latencies, 99.9), 5.0)

    def test_naive_report_contains_just_one_slow_sample(self):
        self.assertEqual(count_slower_than(naive_latencies(self.samples), SLOW_MS), 1)

    def test_only_the_maximum_shows_the_pause(self):
        self.assertEqual(max(naive_latencies(self.samples)), 2_005.0)


class FixMeasureFromIntendedSendTime(unittest.TestCase):
    def setUp(self):
        self.samples = run_closed_loop_test(GC_PAUSE)

    def test_corrected_p99_shows_the_stall(self):
        latencies = corrected_latencies(self.samples)
        self.assertEqual(percentile(latencies, 99), 1_705.0)
        self.assertEqual(percentile(latencies, 99.9), 1_980.0)

    def test_every_user_caught_by_the_pause_is_counted(self):
        # 2 s of pause at one request per 10 ms is about 200 users.
        self.assertEqual(count_slower_than(corrected_latencies(self.samples), SLOW_MS), 201)

    def test_median_is_unchanged(self):
        self.assertEqual(percentile(corrected_latencies(self.samples), 50), SERVICE_TIME_MS)

    def test_report_says_the_generator_fell_behind(self):
        report = schedule_lag_report(self.samples)
        self.assertEqual(report["late_requests"], 397)
        self.assertEqual(report["worst_lag_ms"], 1_995.0)

    def test_healthy_run_reports_the_same_numbers_both_ways(self):
        healthy = run_closed_loop_test(stall=None)
        self.assertEqual(naive_latencies(healthy), corrected_latencies(healthy))
        self.assertEqual(schedule_lag_report(healthy)["late_requests"], 0)


class Percentile(unittest.TestCase):
    def test_nearest_rank_on_small_lists(self):
        self.assertEqual(percentile([1.0, 2.0, 3.0, 4.0], 50), 2.0)
        self.assertEqual(percentile([1.0, 2.0, 3.0, 4.0], 100), 4.0)

    def test_empty_samples_are_rejected(self):
        with self.assertRaises(ValueError):
            percentile([], 99)

    def test_single_sample_latency_both_ways(self):
        late_sample = Sample(intended_send_ms=0.0, actual_send_ms=40.0, completed_ms=45.0)
        self.assertEqual(naive_latencies([late_sample]), [5.0])
        self.assertEqual(corrected_latencies([late_sample]), [45.0])


if __name__ == "__main__":
    unittest.main()
