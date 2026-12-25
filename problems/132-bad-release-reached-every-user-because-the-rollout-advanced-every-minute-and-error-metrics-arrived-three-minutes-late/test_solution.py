import unittest

from solution import (BASELINE_ERROR_RATE, METRIC_DELAY_SECONDS, MetricsPipeline, Service,
                      naive_rollout, rollout, wait_for_complete_data)

BROKEN_RELEASE = 0.20         # one request in five fails
HEALTHY_RELEASE = BASELINE_ERROR_RATE
SLIGHTLY_WORSE_RELEASE = 0.03


class ReproduceProblem(unittest.TestCase):
    def test_broken_release_reaches_every_user(self):
        result = naive_rollout(Service(BROKEN_RELEASE))
        self.assertEqual((result.outcome, result.highest_share), ("completed", 1.0))

    def test_rollout_finishes_before_any_bad_data_is_visible(self):
        result = naive_rollout(Service(BROKEN_RELEASE))
        self.assertLess(result.finished_at, METRIC_DELAY_SECONDS)

    def test_dashboard_still_shows_baseline_two_minutes_after_the_first_step(self):
        service = Service(BROKEN_RELEASE)
        service.set_share(0, 0.10)
        self.assertEqual(MetricsPipeline(service).error_rate(120), BASELINE_ERROR_RATE)


class FixGateOnCompleteData(unittest.TestCase):
    def test_broken_release_is_rolled_back_at_the_first_step(self):
        result = rollout(Service(BROKEN_RELEASE))
        self.assertEqual((result.outcome, result.highest_share), ("rolled back", 0.10))

    def test_rollback_happens_once_the_first_minute_of_data_arrives(self):
        result = rollout(Service(BROKEN_RELEASE))
        self.assertEqual(result.finished_at, 60 + METRIC_DELAY_SECONDS)

    def test_healthy_release_completes_but_takes_longer(self):
        result = rollout(Service(HEALTHY_RELEASE))
        self.assertEqual((result.outcome, result.finished_at), ("completed", 720))

    def test_last_step_is_judged_before_declaring_success(self):
        # 3% errors only cross the 2% line when all traffic is on it.
        result = rollout(Service(SLIGHTLY_WORSE_RELEASE))
        self.assertEqual((result.outcome, result.highest_share), ("rolled back", 1.0))

    def test_waiting_gives_up_if_metrics_never_catch_up(self):
        metrics = MetricsPipeline(Service(HEALTHY_RELEASE))
        with self.assertRaises(TimeoutError):
            wait_for_complete_data(metrics, now=0, needed_until=10**6)


if __name__ == "__main__":
    unittest.main()
