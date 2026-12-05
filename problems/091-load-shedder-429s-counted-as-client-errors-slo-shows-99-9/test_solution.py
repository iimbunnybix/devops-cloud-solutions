import unittest

from solution import (OVERLOAD_HOUR_REQUESTS, SLOW_ENOUGH_TO_BLAME_US_MS, SOURCE_APP,
                      SOURCE_CLIENT_RATE_LIMIT, SOURCE_EDGE, SOURCE_LOAD_SHEDDER,
                      Response, SliReport, Verdict, caused_by_verdict, evaluate,
                      naive_verdict, overload_hour)


def failed_share_percent(groups: list[tuple[int, Response]]) -> float:
    """What customers saw: shed, slow-abandoned and 5xx requests over all requests."""
    failed = 0
    total = 0
    for count, response in groups:
        total += count
        shed = response.source == SOURCE_LOAD_SHEDDER
        waited_long = response.duration_ms >= SLOW_ENOUGH_TO_BLAME_US_MS
        slow_abandon = response.status == 499 and waited_long
        if shed or slow_abandon or response.status >= 500:
            failed += count
    return 100.0 * failed / total


class ReproduceProblem(unittest.TestCase):
    def test_overload_hour_has_120000_requests(self):
        total = sum(count for count, _ in overload_hour())
        self.assertEqual(total, OVERLOAD_HOUR_REQUESTS)

    def test_a_third_of_checkouts_failed_during_the_overload(self):
        self.assertAlmostEqual(failed_share_percent(overload_hour()), 33.1, places=1)

    def test_naive_sli_reports_99_84_percent_during_the_overload(self):
        report = evaluate(overload_hour(), naive_verdict)
        self.assertAlmostEqual(report.availability_percent(), 99.84, places=2)

    def test_naive_rule_excludes_load_shedder_429s(self):
        response = Response(429, SOURCE_LOAD_SHEDDER, 3)
        self.assertEqual(naive_verdict(response), Verdict.EXCLUDED)


class FixClassifyByCause(unittest.TestCase):
    def test_overload_hour_shows_65_7_percent_availability(self):
        report = evaluate(overload_hour(), caused_by_verdict)
        self.assertAlmostEqual(report.availability_percent(), 65.70, places=2)

    def test_overload_hour_counts_39720_bad_requests(self):
        report = evaluate(overload_hour(), caused_by_verdict)
        self.assertEqual((report.good, report.bad, report.excluded), (76_080, 39_720, 4_200))

    def test_load_shedder_response_is_bad(self):
        self.assertEqual(caused_by_verdict(Response(429, SOURCE_LOAD_SHEDDER, 3)), Verdict.BAD)

    def test_load_shedder_is_bad_whatever_status_it_uses(self):
        self.assertEqual(caused_by_verdict(Response(503, SOURCE_LOAD_SHEDDER, 3)), Verdict.BAD)
        self.assertEqual(caused_by_verdict(Response(200, SOURCE_LOAD_SHEDDER, 3)), Verdict.BAD)

    def test_per_client_quota_429_is_excluded(self):
        response = Response(429, SOURCE_CLIENT_RATE_LIMIT, 2)
        self.assertEqual(caused_by_verdict(response), Verdict.EXCLUDED)

    def test_429_with_unknown_source_is_assumed_to_be_ours(self):
        self.assertEqual(caused_by_verdict(Response(429, SOURCE_APP, 5)), Verdict.BAD)

    def test_genuine_client_errors_stay_excluded(self):
        for status in (400, 401, 404, 422):
            with self.subTest(status=status):
                response = Response(status, SOURCE_APP, 20)
                self.assertEqual(caused_by_verdict(response), Verdict.EXCLUDED)

    def test_customer_who_gave_up_after_a_long_wait_is_bad(self):
        response = Response(499, SOURCE_EDGE, SLOW_ENOUGH_TO_BLAME_US_MS)
        self.assertEqual(caused_by_verdict(response), Verdict.BAD)

    def test_customer_who_left_quickly_is_excluded(self):
        response = Response(499, SOURCE_EDGE, SLOW_ENOUGH_TO_BLAME_US_MS - 1)
        self.assertEqual(caused_by_verdict(response), Verdict.EXCLUDED)

    def test_server_errors_and_successes_are_unchanged(self):
        self.assertEqual(caused_by_verdict(Response(503, SOURCE_APP, 30)), Verdict.BAD)
        self.assertEqual(caused_by_verdict(Response(200, SOURCE_APP, 30)), Verdict.GOOD)


class EdgeCases(unittest.TestCase):
    def test_healthy_hour_reads_the_same_under_both_rules(self):
        healthy = [(2_400, Response(422, SOURCE_APP, 40)),
                   (100, Response(500, SOURCE_APP, 30)),
                   (97_500, Response(200, SOURCE_APP, 200))]
        naive = evaluate(healthy, naive_verdict).availability_percent()
        fixed = evaluate(healthy, caused_by_verdict).availability_percent()
        self.assertEqual(naive, fixed)

    def test_period_with_no_valid_requests_reads_100_percent(self):
        self.assertEqual(SliReport(excluded=5).availability_percent(), 100.0)


if __name__ == "__main__":
    unittest.main()
