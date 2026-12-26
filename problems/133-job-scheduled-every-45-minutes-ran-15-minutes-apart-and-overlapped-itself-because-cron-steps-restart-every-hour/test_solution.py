import unittest

from solution import (count_overlaps, expand_field, fixed_interval_run_times,
                      gaps_between_runs, lint_schedule, naive_assumed_gap, run_times_in_day)

EXPORT_JOB_MINUTES = 20


class ReproduceProblem(unittest.TestCase):
    def test_star_slash_45_means_minutes_0_and_45(self):
        self.assertEqual(expand_field("*/45", "minute"), [0, 45])

    def test_runs_alternate_between_45_and_15_minutes_apart(self):
        gaps = gaps_between_runs(run_times_in_day("*/45"))
        self.assertEqual(set(gaps), {45, 15})
        self.assertNotEqual(naive_assumed_gap("*/45"), min(gaps))

    def test_twenty_minute_job_overlaps_itself_every_hour(self):
        self.assertEqual(count_overlaps(run_times_in_day("*/45"), EXPORT_JOB_MINUTES), 24)

    def test_hour_steps_have_the_same_trap(self):
        # "Every 5 hours" runs at 0, 5, 10, 15, 20, then again at midnight: 4 hours later.
        gaps = gaps_between_runs(run_times_in_day("0", "*/5"))
        self.assertEqual(gaps, [300, 300, 300, 300, 240])


class FixLintCatchesUnevenSchedules(unittest.TestCase):
    def test_star_slash_45_is_flagged_as_uneven_and_overlapping(self):
        warnings = lint_schedule("*/45", job_duration_minutes=EXPORT_JOB_MINUTES)
        self.assertEqual(len(warnings), 2)
        self.assertIn("between 15 and 45 minutes", warnings[0])
        self.assertIn("will overlap", warnings[1])

    def test_steps_that_divide_the_hour_are_clean(self):
        for step in ("*/5", "*/10", "*/15", "*/20", "*/30"):
            self.assertEqual(lint_schedule(step, job_duration_minutes=4), [], step)

    def test_every_five_hours_is_flagged(self):
        self.assertTrue(lint_schedule("0", "*/5"))

    def test_slow_job_on_an_even_schedule_is_flagged_for_overlap(self):
        warnings = lint_schedule("*/15", job_duration_minutes=EXPORT_JOB_MINUTES)
        self.assertEqual(len(warnings), 1)
        self.assertIn("will overlap", warnings[0])


class FixExpandsCronFieldsCorrectly(unittest.TestCase):
    def test_list_and_range_with_step(self):
        self.assertEqual(expand_field("5,10-20/5", "minute"), [5, 10, 15, 20])

    def test_start_with_step_runs_to_end_of_range(self):
        self.assertEqual(expand_field("10/20", "minute"), [10, 30, 50])

    def test_out_of_range_value_is_rejected(self):
        with self.assertRaises(ValueError):
            expand_field("75", "minute")

    def test_zero_step_is_rejected(self):
        with self.assertRaises(ValueError):
            expand_field("*/0", "minute")


class FixFixedIntervalScheduler(unittest.TestCase):
    def test_true_45_minute_interval_has_even_gaps_within_the_day(self):
        times = fixed_interval_run_times(45)
        self.assertEqual(len(times), 32)
        self.assertEqual({later - earlier for earlier, later in zip(times, times[1:])}, {45})

    def test_true_interval_never_overlaps_the_twenty_minute_job(self):
        times = fixed_interval_run_times(45)
        self.assertEqual(count_overlaps(times, EXPORT_JOB_MINUTES), 0)

    def test_interval_must_be_positive(self):
        with self.assertRaises(ValueError):
            fixed_interval_run_times(0)


if __name__ == "__main__":
    unittest.main()
