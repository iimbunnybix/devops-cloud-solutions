import unittest

from solution import (DEFAULT_INTERVAL_SECONDS, MisfirePolicy, RunRequest, covered_seconds,
                      naive_due_runs, next_last_tick, plan_runs)

MINUTE = 60
HOUR = 60 * MINUTE
INTERVAL = DEFAULT_INTERVAL_SECONDS
# The scheduler's last successful tick before the outage (a fixed fake clock).
LAST_TICK = 1_000 * INTERVAL
OUTAGE = 6 * HOUR


def recovered_at(delay_seconds: int = 30) -> int:
    """'Now' when the scheduler comes back: six hours later plus a little."""
    return LAST_TICK + OUTAGE + delay_seconds


class ReproduceProblem(unittest.TestCase):
    def test_naive_scheduler_starts_every_missed_run_at_once(self):
        runs = naive_due_runs(LAST_TICK, recovered_at())
        self.assertEqual(len(runs), 72)

    def test_naive_scheduler_is_fine_when_healthy(self):
        runs = naive_due_runs(LAST_TICK, LAST_TICK + INTERVAL)
        self.assertEqual(len(runs), 1)


class FixCoalesce(unittest.TestCase):
    def test_outage_produces_a_single_catch_up_run(self):
        runs = plan_runs(LAST_TICK, recovered_at(), MisfirePolicy.COALESCE)
        self.assertEqual(len(runs), 1)

    def test_catch_up_run_covers_the_whole_gap_without_losing_data(self):
        runs = plan_runs(LAST_TICK, recovered_at(), MisfirePolicy.COALESCE)
        self.assertEqual(runs[0], RunRequest(LAST_TICK + OUTAGE, LAST_TICK, LAST_TICK + OUTAGE))
        naive = naive_due_runs(LAST_TICK, recovered_at())
        self.assertEqual(covered_seconds(runs), covered_seconds(naive))

    def test_healthy_tick_behaves_like_the_original(self):
        now = LAST_TICK + INTERVAL
        runs = plan_runs(LAST_TICK, now, MisfirePolicy.COALESCE)
        self.assertEqual(runs, naive_due_runs(LAST_TICK, now))

    def test_nothing_runs_before_the_next_tick(self):
        self.assertEqual(plan_runs(LAST_TICK, LAST_TICK + INTERVAL - 1,
                                   MisfirePolicy.COALESCE), [])


class FixSkipLate(unittest.TestCase):
    def test_late_runs_are_dropped_after_an_outage(self):
        runs = plan_runs(LAST_TICK, recovered_at(delay_seconds=3 * MINUTE),
                         MisfirePolicy.SKIP_LATE)
        self.assertEqual(runs, [])

    def test_newest_run_still_starts_if_within_deadline(self):
        runs = plan_runs(LAST_TICK, recovered_at(delay_seconds=30), MisfirePolicy.SKIP_LATE)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].scheduled_for, LAST_TICK + OUTAGE)

    def test_skipped_ticks_are_not_retried_on_the_next_check(self):
        now = recovered_at(delay_seconds=3 * MINUTE)
        remembered = next_last_tick(LAST_TICK, now)
        self.assertEqual(remembered, LAST_TICK + OUTAGE)
        self.assertEqual(plan_runs(remembered, now + 1, MisfirePolicy.SKIP_LATE), [])


class FixEdgeCases(unittest.TestCase):
    def test_clock_stepping_backwards_starts_nothing(self):
        self.assertEqual(plan_runs(LAST_TICK, LAST_TICK - HOUR, MisfirePolicy.COALESCE), [])

    def test_non_positive_interval_is_rejected(self):
        with self.assertRaises(ValueError):
            plan_runs(LAST_TICK, recovered_at(), MisfirePolicy.COALESCE, interval_seconds=0)


if __name__ == "__main__":
    unittest.main()
