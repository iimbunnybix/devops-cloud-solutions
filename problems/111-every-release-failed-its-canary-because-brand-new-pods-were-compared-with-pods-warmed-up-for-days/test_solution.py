import random
import unittest

from solution import (PodGroup, UnfairComparison, canary_gate, compare_fairly, expected_latency_ms,
                      naive_canary_gate)

NINE_DAYS_IN_MINUTES = 9 * 24 * 60
RELEASES = 200
UNCHANGED = 1.0
THIRTY_PERCENT_SLOWER = 1.3
FLEET = PodGroup(version_slowdown=1.0, started_at_minute=0)


def count_promoted(gate, version_slowdown: float) -> int:
    """Run the gate for many releases, each with different random noise."""
    promoted = 0
    for seed in range(RELEASES):
        verdict = gate(version_slowdown, FLEET, NINE_DAYS_IN_MINUTES, random.Random(seed))
        if verdict.promote:
            promoted += 1
    return promoted


class ReproduceProblem(unittest.TestCase):
    def test_every_release_without_any_change_is_rolled_back(self):
        self.assertEqual(count_promoted(naive_canary_gate, UNCHANGED), 0)

    def test_unchanged_release_looks_33_to_49_percent_slower(self):
        for seed in range(RELEASES):
            verdict = naive_canary_gate(UNCHANGED, FLEET, NINE_DAYS_IN_MINUTES, random.Random(seed))
            self.assertGreater(verdict.latency_ratio, 1.33)
            self.assertLess(verdict.latency_ratio, 1.50)

    def test_raising_the_threshold_would_let_a_slow_release_through(self):
        # Measured warm, a 30% slower release scores below the unchanged cold one above.
        warm_canary = expected_latency_ms(PodGroup(THIRTY_PERCENT_SLOWER, 0), NINE_DAYS_IN_MINUTES)
        warm_fleet = expected_latency_ms(FLEET, NINE_DAYS_IN_MINUTES)
        self.assertAlmostEqual(warm_canary / warm_fleet, 1.3)


class FixFreshBaseline(unittest.TestCase):
    def test_every_release_without_any_change_is_promoted(self):
        self.assertEqual(count_promoted(canary_gate, UNCHANGED), RELEASES)

    def test_every_release_that_is_thirty_percent_slower_is_rolled_back(self):
        self.assertEqual(count_promoted(canary_gate, THIRTY_PERCENT_SLOWER), 0)

    def test_faster_release_is_promoted(self):
        self.assertEqual(count_promoted(canary_gate, 0.9), RELEASES)

    def test_baseline_runs_the_current_version_even_if_it_is_already_slow(self):
        slow_fleet = PodGroup(THIRTY_PERCENT_SLOWER, started_at_minute=0)
        verdict = canary_gate(THIRTY_PERCENT_SLOWER, slow_fleet, NINE_DAYS_IN_MINUTES, random.Random(1))
        self.assertTrue(verdict.promote)

    def test_groups_of_different_ages_are_refused(self):
        canary = PodGroup(UNCHANGED, started_at_minute=100)
        with self.assertRaises(UnfairComparison):
            compare_fairly(canary, FLEET, 100, random.Random(1))

    def test_groups_started_within_a_minute_are_accepted(self):
        canary = PodGroup(UNCHANGED, started_at_minute=100)
        baseline = PodGroup(UNCHANGED, started_at_minute=99)
        self.assertTrue(compare_fairly(canary, baseline, 100, random.Random(1)).promote)


if __name__ == "__main__":
    unittest.main()
