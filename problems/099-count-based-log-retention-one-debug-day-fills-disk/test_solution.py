import unittest

from solution import (MEBIBYTE, LogFile, budget_retention, naive_count_retention)

NORMAL_DAY_BYTES = 500 * MEBIBYTE
DEBUG_DAY_BYTES = 20_000 * MEBIBYTE          # one day with debug logging on
LOG_VOLUME_BYTES = 10_000 * MEBIBYTE         # 10,000 MiB volume for logs
LOG_BUDGET_BYTES = 8_000 * MEBIBYTE          # leave headroom on the volume


def daily_files(sizes: list[int]) -> list[LogFile]:
    """Rotated daily files, oldest first; the last one is the active file."""
    files = []
    for day, size in enumerate(sizes):
        is_active = day == len(sizes) - 1
        files.append(LogFile(f"app.log.{day}", size, rotated_at=day, is_active=is_active))
    return files


def week_with_one_debug_day() -> list[LogFile]:
    """Ten days of logs; day 6 had debug logging on."""
    sizes = [NORMAL_DAY_BYTES] * 10
    sizes[6] = DEBUG_DAY_BYTES
    return daily_files(sizes)


class ReproduceProblem(unittest.TestCase):
    def test_count_retention_keeps_more_bytes_than_the_volume_holds(self):
        plan = naive_count_retention(week_with_one_debug_day())
        self.assertEqual(len(plan.keep), 7)
        self.assertGreater(plan.kept_bytes(), LOG_VOLUME_BYTES)

    def test_count_retention_is_fine_on_normal_days(self):
        plan = naive_count_retention(daily_files([NORMAL_DAY_BYTES] * 10))
        self.assertLess(plan.kept_bytes(), LOG_VOLUME_BYTES)


class FixByteBudgetRetention(unittest.TestCase):
    def test_kept_files_fit_the_budget_after_a_debug_day(self):
        plan = budget_retention(week_with_one_debug_day(), LOG_BUDGET_BYTES)
        self.assertLessEqual(plan.kept_bytes(), LOG_BUDGET_BYTES)
        self.assertIsNone(plan.alert)

    def test_newest_files_are_kept_and_the_huge_one_deleted(self):
        plan = budget_retention(week_with_one_debug_day(), LOG_BUDGET_BYTES)
        kept_names = {log_file.name for log_file in plan.keep}
        self.assertEqual(kept_names, {"app.log.9", "app.log.8", "app.log.7"})
        self.assertIn("app.log.6", {log_file.name for log_file in plan.delete})

    def test_no_older_file_is_kept_once_a_newer_one_is_deleted(self):
        sizes = [100 * MEBIBYTE, 100 * MEBIBYTE, DEBUG_DAY_BYTES, 100 * MEBIBYTE]
        plan = budget_retention(daily_files(sizes), LOG_BUDGET_BYTES)
        self.assertEqual([log_file.name for log_file in plan.keep], ["app.log.3"])

    def test_normal_days_still_keep_seven_files(self):
        plan = budget_retention(daily_files([NORMAL_DAY_BYTES] * 10), LOG_BUDGET_BYTES)
        self.assertEqual(len(plan.keep), 7)

    def test_active_file_is_never_deleted_even_when_over_budget(self):
        sizes = [NORMAL_DAY_BYTES, DEBUG_DAY_BYTES]
        plan = budget_retention(daily_files(sizes), LOG_BUDGET_BYTES)
        self.assertEqual([log_file.name for log_file in plan.keep], ["app.log.1"])
        self.assertIn("over the 8000 MiB log budget", plan.alert)

    def test_file_exactly_filling_the_budget_is_kept(self):
        sizes = [LOG_BUDGET_BYTES - NORMAL_DAY_BYTES, NORMAL_DAY_BYTES]
        plan = budget_retention(daily_files(sizes), LOG_BUDGET_BYTES)
        self.assertEqual(plan.kept_bytes(), LOG_BUDGET_BYTES)
        self.assertEqual(plan.delete, [])

    def test_empty_directory_gives_empty_plan(self):
        plan = budget_retention([], LOG_BUDGET_BYTES)
        self.assertEqual((plan.keep, plan.delete, plan.alert), ([], [], None))

    def test_non_positive_budget_is_rejected(self):
        with self.assertRaises(ValueError):
            budget_retention(week_with_one_debug_day(), 0)


if __name__ == "__main__":
    unittest.main()
