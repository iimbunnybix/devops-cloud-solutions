import math
import unittest

from solution import (GIB, DiskStats, database_can_write, disk_after_writing,
                      first_page_hour, first_write_failure_hour, hours_until_full,
                      naive_should_page, naive_usage_percent, should_page, usage_percent)

DISK = 1_000 * GIB
START = 800 * GIB
GROWTH_PER_HOUR = 2 * GIB
HORIZON_HOURS = 200


class ReproduceProblem(unittest.TestCase):
    def test_database_cannot_write_when_naive_usage_shows_95_percent(self):
        stats = disk_after_writing(DISK, 950 * GIB)
        self.assertEqual(naive_usage_percent(stats), 95.0)
        self.assertFalse(database_can_write(stats, 1))

    def test_naive_alert_never_fires_before_writes_fail(self):
        self.assertEqual(first_write_failure_hour(DISK, START, GROWTH_PER_HOUR, HORIZON_HOURS), 75)
        self.assertIsNone(first_page_hour(naive_should_page, DISK, START, GROWTH_PER_HOUR,
                                          HORIZON_HOURS))


class FixDfStyleUsage(unittest.TestCase):
    def test_full_for_the_database_reads_as_100_percent(self):
        self.assertEqual(usage_percent(disk_after_writing(DISK, 950 * GIB)), 100.0)

    def test_usage_rounds_up_like_df(self):
        self.assertEqual(usage_percent(DiskStats(total_bytes=100, free_bytes=55, available_bytes=50)), 48.0)

    def test_root_can_still_write_into_the_reserve(self):
        stats = disk_after_writing(DISK, 950 * GIB)
        self.assertEqual(stats.free_bytes, 50 * GIB)

    def test_fixed_alert_pages_23_hours_before_writes_fail(self):
        page_hour = first_page_hour(should_page, DISK, START, GROWTH_PER_HOUR, HORIZON_HOURS)
        self.assertEqual(page_hour, 52)

    def test_no_reserve_gives_the_same_number_as_the_naive_formula(self):
        stats = disk_after_writing(DISK, 500 * GIB, reserved_fraction=0.0)
        self.assertEqual(usage_percent(stats), naive_usage_percent(stats))


class FixTimeToFull(unittest.TestCase):
    def test_fast_growth_pages_while_usage_is_still_low(self):
        stats = disk_after_writing(DISK, 600 * GIB)
        self.assertTrue(should_page(stats, growth_bytes_per_hour=40 * GIB))

    def test_shrinking_disk_never_runs_out(self):
        stats = disk_after_writing(DISK, 600 * GIB)
        self.assertEqual(hours_until_full(stats, -1 * GIB), math.inf)
        self.assertFalse(should_page(stats, -1 * GIB))


if __name__ == "__main__":
    unittest.main()
