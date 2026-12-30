import unittest

from solution import (LOCK_TIMEOUT_MS, BlockedWindow, checkout_traffic, lock_attempt,
                      migrate_with_lock_timeout, naive_migrate, query_latency_ms)

REPORT_QUERY_ENDS_MS = 240_000   # a 4-minute report started just before the deploy
MIGRATION_STARTS_MS = 5_000
ALTER_MS = 100
DURATION_MS = 300_000
CHECKOUT_EVERY_MS = 50          # 20 checkout queries a second
CHECKOUT_QUERY_MS = 10


def traffic(result):
    return checkout_traffic(result.windows, DURATION_MS, CHECKOUT_EVERY_MS, CHECKOUT_QUERY_MS)


class ReproduceProblem(unittest.TestCase):
    def test_alter_waits_for_the_report_query_to_finish(self):
        result = naive_migrate(MIGRATION_STARTS_MS, REPORT_QUERY_ENDS_MS, ALTER_MS)
        self.assertEqual(result.windows, [BlockedWindow(5_000, 240_100)])

    def test_checkout_is_blocked_for_almost_four_minutes(self):
        report = traffic(naive_migrate(MIGRATION_STARTS_MS, REPORT_QUERY_ENDS_MS, ALTER_MS))
        self.assertEqual(report.timed_out, 4_603)
        self.assertEqual(report.worst_latency_ms, 235_110)

    def test_queries_before_the_alter_are_not_affected(self):
        windows = [BlockedWindow(5_000, 240_100)]
        self.assertEqual(query_latency_ms(4_950, CHECKOUT_QUERY_MS, windows), CHECKOUT_QUERY_MS)


class FixLockTimeoutWithRetries(unittest.TestCase):
    def setUp(self):
        self.result = migrate_with_lock_timeout(MIGRATION_STARTS_MS, REPORT_QUERY_ENDS_MS, ALTER_MS)

    def test_migration_is_applied_after_the_report_finishes(self):
        self.assertTrue(self.result.applied)
        self.assertEqual(self.result.attempts, 9)
        self.assertEqual(self.result.windows[-1], BlockedWindow(261_000, 261_100))

    def test_no_checkout_query_times_out(self):
        self.assertEqual(traffic(self.result).timed_out, 0)

    def test_worst_checkout_delay_is_the_lock_timeout(self):
        self.assertEqual(traffic(self.result).worst_latency_ms, LOCK_TIMEOUT_MS + CHECKOUT_QUERY_MS)

    def test_each_failed_attempt_blocks_for_at_most_the_lock_timeout(self):
        for window in self.result.windows[:-1]:
            self.assertEqual(window.end_ms - window.start_ms, LOCK_TIMEOUT_MS)

    def test_free_table_is_altered_on_the_first_attempt(self):
        result = migrate_with_lock_timeout(MIGRATION_STARTS_MS, 0, ALTER_MS)
        self.assertEqual((result.applied, result.attempts), (True, 1))

    def test_migration_reports_failure_after_max_attempts(self):
        result = migrate_with_lock_timeout(0, 10**9, ALTER_MS, max_attempts=3)
        self.assertEqual((result.applied, result.attempts), (False, 3))

    def test_wait_exactly_at_the_lock_timeout_is_granted(self):
        applied, _ = lock_attempt(0, LOCK_TIMEOUT_MS, ALTER_MS, LOCK_TIMEOUT_MS)
        self.assertTrue(applied)


if __name__ == "__main__":
    unittest.main()
