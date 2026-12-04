import unittest

from solution import (EVALUATION_INTERVAL_SECONDS, RESOLVE_AFTER_SECONDS,
                      FIRE_THRESHOLD_PERCENT, HysteresisAlert, Sample,
                      evaluate_with_hysteresis, incident_series, naive_evaluate)


def series(values: list[float]) -> list[Sample]:
    """One sample per evaluation interval, starting at t = 0."""
    samples = []
    for index, value in enumerate(values):
        samples.append(Sample(index * EVALUATION_INTERVAL_SECONDS, value))
    return samples


MINUTES_TO_RESOLVE = RESOLVE_AFTER_SECONDS // EVALUATION_INTERVAL_SECONDS


class ReproduceProblem(unittest.TestCase):
    def test_hovering_error_rate_pages_17_times_for_one_incident(self):
        notifications = naive_evaluate(incident_series())
        self.assertEqual(len(notifications.pages), 17)

    def test_every_dip_under_the_threshold_sends_a_resolve(self):
        notifications = naive_evaluate(incident_series())
        self.assertEqual(len(notifications.resolves), 17)

    def test_alternating_values_page_on_every_rise(self):
        notifications = naive_evaluate(series([5.5, 4.9, 5.5, 4.9, 5.5]))
        self.assertEqual(len(notifications.pages), 3)


class FixWithHysteresis(unittest.TestCase):
    def test_hovering_incident_pages_once(self):
        notifications = evaluate_with_hysteresis(incident_series())
        self.assertEqual(notifications.pages, [720])

    def test_incident_resolves_ten_minutes_after_recovery(self):
        # The error rate is healthy again from t = 4200 s (minute 70).
        notifications = evaluate_with_hysteresis(incident_series())
        self.assertEqual(notifications.resolves, [4200 + RESOLVE_AFTER_SECONDS])

    def test_values_between_thresholds_keep_the_alert_firing(self):
        alert = HysteresisAlert()
        notifications = evaluate_with_hysteresis(series([6.0] + [4.5] * 30), alert)
        self.assertEqual(notifications.resolves, [])
        self.assertTrue(alert.firing)

    def test_short_dip_below_resolve_threshold_does_not_resolve(self):
        values = [6.0] + [3.0] * (MINUTES_TO_RESOLVE - 1) + [6.0]
        notifications = evaluate_with_hysteresis(series(values))
        self.assertEqual(len(notifications.pages), 1)
        self.assertEqual(notifications.resolves, [])

    def test_bad_value_restarts_the_quiet_window(self):
        values = [6.0] + [3.0] * 5 + [4.5] + [3.0] * (MINUTES_TO_RESOLVE + 1)
        notifications = evaluate_with_hysteresis(series(values))
        # Quiet streak restarts at index 7; resolve lands 10 minutes later.
        expected = (7 + MINUTES_TO_RESOLVE) * EVALUATION_INTERVAL_SECONDS
        self.assertEqual(notifications.resolves, [expected])

    def test_new_incident_after_a_resolve_pages_again(self):
        values = [6.0] + [1.0] * (MINUTES_TO_RESOLVE + 1) + [6.0]
        notifications = evaluate_with_hysteresis(series(values))
        self.assertEqual(len(notifications.pages), 2)
        self.assertEqual(len(notifications.resolves), 1)

    def test_value_exactly_at_fire_threshold_does_not_fire(self):
        notifications = evaluate_with_hysteresis(series([FIRE_THRESHOLD_PERCENT] * 5))
        self.assertEqual(notifications.pages, [])

    def test_hysteresis_without_a_resolve_delay_still_flaps(self):
        no_delay = HysteresisAlert(resolve_after_seconds=0)
        notifications = evaluate_with_hysteresis(incident_series(), no_delay)
        self.assertEqual(len(notifications.pages), 10)

    def test_resolve_threshold_above_fire_threshold_is_rejected(self):
        with self.assertRaises(ValueError):
            HysteresisAlert(fire_threshold=5.0, resolve_threshold=6.0)


if __name__ == "__main__":
    unittest.main()
