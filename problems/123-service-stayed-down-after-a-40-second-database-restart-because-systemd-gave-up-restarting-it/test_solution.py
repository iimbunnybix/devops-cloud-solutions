import unittest

from solution import (
    PAGE_AFTER_DOWN_MS,
    RestartPolicy,
    can_give_up,
    naive_policy,
    patient_policy,
    simulate_outage,
)

DATABASE_RESTART_MS = 40_000
ONE_HOUR_MS = 3_600_000


class ReproduceProblem(unittest.TestCase):
    def setUp(self):
        self.outcome = simulate_outage(naive_policy(), DATABASE_RESTART_MS, ONE_HOUR_MS)

    def test_supervisor_gives_up_after_one_second(self):
        self.assertEqual(self.outcome.start_attempts, 5)
        self.assertEqual(self.outcome.gave_up_at_ms, 1_000)

    def test_service_stays_down_although_the_database_came_back(self):
        self.assertIsNone(self.outcome.recovered_at_ms)

    def test_a_very_short_blip_hides_the_problem(self):
        outcome = simulate_outage(naive_policy(), database_back_at_ms=500, stop_at_ms=ONE_HOUR_MS)
        self.assertEqual(outcome.recovered_at_ms, 600)


class FixKeepsTrying(unittest.TestCase):
    def test_service_recovers_soon_after_the_database(self):
        outcome = simulate_outage(patient_policy(), DATABASE_RESTART_MS, ONE_HOUR_MS)
        self.assertIsNone(outcome.gave_up_at_ms)
        self.assertEqual(outcome.recovered_at_ms, 42_000)
        self.assertEqual(outcome.start_attempts, 21)

    def test_supervisor_never_gives_up_during_a_long_outage(self):
        outcome = simulate_outage(patient_policy(), database_back_at_ms=ONE_HOUR_MS // 2,
                                  stop_at_ms=ONE_HOUR_MS)
        self.assertIsNone(outcome.gave_up_at_ms)
        self.assertIsNotNone(outcome.recovered_at_ms)

    def test_uneven_limits_are_rounded_to_a_safe_delay(self):
        policy = patient_policy(max_starts=3, limit_window_ms=10_000)
        self.assertEqual(policy.restart_delay_ms, 3_334)
        self.assertFalse(can_give_up(policy))


class FixPagesWhenDownTooLong(unittest.TestCase):
    def test_service_that_never_recovers_pages_after_two_minutes(self):
        outcome = simulate_outage(patient_policy(), database_back_at_ms=2 * ONE_HOUR_MS,
                                  stop_at_ms=ONE_HOUR_MS)
        self.assertEqual(outcome.paged_at_ms, PAGE_AFTER_DOWN_MS)

    def test_page_also_covers_a_supervisor_that_gave_up(self):
        outcome = simulate_outage(naive_policy(), DATABASE_RESTART_MS, ONE_HOUR_MS)
        self.assertEqual(outcome.paged_at_ms, PAGE_AFTER_DOWN_MS)

    def test_short_outage_does_not_page(self):
        outcome = simulate_outage(patient_policy(), DATABASE_RESTART_MS, ONE_HOUR_MS)
        self.assertIsNone(outcome.paged_at_ms)


class FixChecksPoliciesInCi(unittest.TestCase):
    def test_default_policy_is_flagged(self):
        self.assertTrue(can_give_up(naive_policy()))

    def test_patient_policy_passes(self):
        self.assertFalse(can_give_up(patient_policy()))

    def test_delay_just_below_the_safe_value_is_flagged(self):
        policy = RestartPolicy(restart_delay_ms=1_999, max_starts=5, limit_window_ms=10_000)
        self.assertTrue(can_give_up(policy))


if __name__ == "__main__":
    unittest.main()
