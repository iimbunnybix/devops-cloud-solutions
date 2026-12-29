import unittest

from solution import (INCREASE_THRESHOLD, Sample, firing_minutes, increase, is_firing,
                      naive_is_firing, windowed_increase)

SCRAPE_SECONDS = 15
MINUTE = 60
HOUR = 60 * MINUTE


def healthy_long_lived_pod(hours: int) -> list[Sample]:
    """A pod up for a week: 98 errors already, then one harmless error every 10 minutes."""
    samples = []
    for timestamp in range(0, hours * HOUR + 1, SCRAPE_SECONDS):
        errors = 98 + timestamp // (10 * MINUTE)
        samples.append(Sample(timestamp, errors))
    return samples


def crash_looping_pod(hours: int) -> list[Sample]:
    """A broken pod: 30 errors a minute, restarted (counter back to 0) every 3 minutes."""
    samples = []
    restart_every = 3 * MINUTE
    for timestamp in range(0, hours * HOUR + 1, SCRAPE_SECONDS):
        seconds_since_restart = timestamp % restart_every
        samples.append(Sample(timestamp, seconds_since_restart // 2))
    return samples


def burst_then_fixed_pod() -> list[Sample]:
    """150 errors over the first 5 minutes, then the bug is fixed and no new errors."""
    samples = []
    for timestamp in range(0, 2 * HOUR + 1, SCRAPE_SECONDS):
        errors = min(timestamp // 2, 150)
        samples.append(Sample(timestamp, errors))
    return samples


class ReproduceProblem(unittest.TestCase):
    def test_healthy_long_lived_pod_fires_for_the_whole_weekend(self):
        samples = healthy_long_lived_pod(hours=48)
        steps = firing_minutes(samples, 0, 48 * HOUR, MINUTE, "naive")
        self.assertEqual(steps, 2851)  # every minute after the first 30

    def test_crash_looping_pod_never_fires(self):
        samples = crash_looping_pod(hours=2)
        self.assertEqual(firing_minutes(samples, 0, 2 * HOUR, MINUTE, "naive"), 0)

    def test_alert_never_resolves_after_the_bug_is_fixed(self):
        samples = burst_then_fixed_pod()
        self.assertTrue(naive_is_firing(samples))


class FixIncreaseOverWindow(unittest.TestCase):
    def test_healthy_long_lived_pod_never_fires(self):
        samples = healthy_long_lived_pod(hours=48)
        self.assertEqual(firing_minutes(samples, 0, 48 * HOUR, MINUTE, "windowed"), 0)

    def test_crash_looping_pod_fires(self):
        samples = crash_looping_pod(hours=2)
        self.assertTrue(is_firing(samples, now=HOUR))

    def test_crash_looping_pod_fires_on_every_minute_after_the_first_window(self):
        samples = crash_looping_pod(hours=2)
        steps = firing_minutes(samples, 5 * MINUTE, 2 * HOUR, MINUTE, "windowed")
        self.assertEqual(steps, 116)

    def test_alert_resolves_once_errors_stop(self):
        samples = burst_then_fixed_pod()
        self.assertTrue(is_firing(samples, now=5 * MINUTE))
        self.assertFalse(is_firing(samples, now=10 * MINUTE))

    def test_increase_counts_errors_after_a_reset(self):
        samples = [Sample(0, 80), Sample(15, 90), Sample(30, 5), Sample(45, 12)]
        self.assertEqual(increase(samples), 10 + 5 + 7)

    def test_flat_counter_has_zero_increase(self):
        samples = [Sample(0, 500), Sample(15, 500), Sample(30, 500)]
        self.assertEqual(increase(samples), 0)


class FixEdgeCases(unittest.TestCase):
    def test_no_samples_does_not_fire(self):
        self.assertFalse(is_firing([], now=0))
        self.assertFalse(naive_is_firing([]))

    def test_single_sample_has_no_increase(self):
        self.assertEqual(windowed_increase([Sample(0, 1000)], now=0), 0)

    def test_samples_older_than_the_window_are_ignored(self):
        samples = [Sample(0, 0), Sample(15, 500), Sample(600, 500), Sample(615, 501)]
        self.assertEqual(windowed_increase(samples, now=615), 1)

    def test_increase_exactly_at_threshold_does_not_fire(self):
        samples = [Sample(0, 0), Sample(60, INCREASE_THRESHOLD)]
        self.assertFalse(is_firing(samples, now=60))

    def test_increase_just_above_threshold_fires(self):
        samples = [Sample(0, 0), Sample(60, INCREASE_THRESHOLD + 1)]
        self.assertTrue(is_firing(samples, now=60))


if __name__ == "__main__":
    unittest.main()
