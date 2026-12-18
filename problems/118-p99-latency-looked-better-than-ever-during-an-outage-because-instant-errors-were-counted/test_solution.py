import random
import unittest

from solution import (Request, latency_report, naive_p99, naive_should_page, percentile,
                      should_page, simulate_traffic)

REQUEST_COUNT = 20_000


def normal_traffic() -> list[Request]:
    return simulate_traffic(random.Random(1), REQUEST_COUNT, fast_fail_ratio=0.0, slowdown=1.0)


def outage_traffic() -> list[Request]:
    """Database three times slower; the circuit breaker fails 70% of requests in 2 ms."""
    return simulate_traffic(random.Random(2), REQUEST_COUNT, fast_fail_ratio=0.7, slowdown=3.0)


class ReproduceProblem(unittest.TestCase):
    def test_p99_of_all_requests_drops_during_the_outage(self):
        self.assertEqual(round(naive_p99(normal_traffic())), 745)
        self.assertEqual(round(naive_p99(outage_traffic())), 599)

    def test_latency_alert_stays_quiet_during_the_outage(self):
        self.assertFalse(naive_should_page(outage_traffic()))


class FixSplitByOutcome(unittest.TestCase):
    def test_successful_requests_show_the_real_slowdown(self):
        report = latency_report(outage_traffic())
        self.assertEqual(round(report.success_p99_ms), 2112)

    def test_failed_requests_are_reported_as_an_error_ratio(self):
        report = latency_report(outage_traffic())
        self.assertAlmostEqual(report.error_ratio, 0.698, places=3)
        self.assertEqual(report.error_p99_ms, 2.0)

    def test_outage_pages(self):
        self.assertTrue(should_page(outage_traffic()))

    def test_normal_traffic_does_not_page(self):
        self.assertFalse(should_page(normal_traffic()))

    def test_slow_successes_without_errors_page(self):
        slow = simulate_traffic(random.Random(3), REQUEST_COUNT, fast_fail_ratio=0.0, slowdown=3.0)
        self.assertTrue(should_page(slow))

    def test_slow_timeouts_do_not_count_as_slow_successes(self):
        requests = [Request(100.0, 200)] * 99 + [Request(30_000.0, 504)]
        report = latency_report(requests)
        self.assertEqual(report.success_p99_ms, 100.0)
        self.assertEqual(report.error_p99_ms, 30_000.0)

    def test_client_errors_count_as_served_requests(self):
        requests = [Request(50.0, 404)] * 10
        self.assertEqual(latency_report(requests).error_ratio, 0.0)

    def test_all_requests_failing_has_no_success_latency(self):
        report = latency_report([Request(2.0, 503)] * 5)
        self.assertIsNone(report.success_p99_ms)
        self.assertEqual(report.error_ratio, 1.0)


class Percentile(unittest.TestCase):
    def test_nearest_rank_percentile(self):
        self.assertEqual(percentile(list(range(1, 101)), 99), 99)
        self.assertEqual(percentile([5.0], 99), 5.0)


if __name__ == "__main__":
    unittest.main()
