import unittest

from solution import (ALERT_RATIO, MIB, SUSTAINED_SAMPLES, MemorySample, alert_start_minutes,
                      first_minute_out_of_memory, naive_alert_minutes, nightly_batch_night,
                      slow_leak, working_set_bytes)

LIMIT = 1024 * MIB


def steady(minutes: int, current_mib: int, inactive_file_mib: int) -> list[MemorySample]:
    """The same reading repeated for the given number of minutes."""
    return [MemorySample(minute, current_mib * MIB, inactive_file_mib * MIB, LIMIT)
            for minute in range(minutes)]


class ReproduceProblem(unittest.TestCase):
    def test_nightly_job_pages_although_the_service_is_healthy(self):
        night = nightly_batch_night()
        self.assertEqual(len(naive_alert_minutes(night)), 44)
        self.assertIsNone(first_minute_out_of_memory(night))

    def test_every_sample_above_the_threshold_is_a_page(self):
        self.assertEqual(naive_alert_minutes(steady(3, 1000, 0)), [0, 1, 2])


class FixAlertOnWorkingSet(unittest.TestCase):
    def test_page_cache_from_the_nightly_job_does_not_page(self):
        self.assertEqual(alert_start_minutes(nightly_batch_night()), [])

    def test_slow_leak_pages_well_before_the_oom_kill(self):
        leak = slow_leak()
        self.assertEqual(alert_start_minutes(leak), [160])
        self.assertEqual(first_minute_out_of_memory(leak), 181)

    def test_working_set_subtracts_only_inactive_file_cache(self):
        sample = MemorySample(0, 900 * MIB, 200 * MIB, LIMIT)
        self.assertEqual(working_set_bytes(sample), 700 * MIB)

    def test_working_set_never_goes_negative(self):
        self.assertEqual(working_set_bytes(MemorySample(0, 10 * MIB, 20 * MIB, LIMIT)), 0)


class FixSustainedAndDeduplicated(unittest.TestCase):
    def test_short_spike_does_not_page(self):
        samples = steady(SUSTAINED_SAMPLES - 1, 1000, 0) + [MemorySample(9, 100 * MIB, 0, LIMIT)]
        self.assertEqual(alert_start_minutes(samples), [])

    def test_long_incident_pages_once(self):
        self.assertEqual(alert_start_minutes(steady(30, 1000, 0)), [SUSTAINED_SAMPLES - 1])

    def test_new_incident_after_recovery_pages_again(self):
        first = steady(SUSTAINED_SAMPLES, 1000, 0)
        recovery = [MemorySample(SUSTAINED_SAMPLES, 100 * MIB, 0, LIMIT)]
        second = [MemorySample(SUSTAINED_SAMPLES + 1 + index, 1000 * MIB, 0, LIMIT)
                  for index in range(SUSTAINED_SAMPLES)]
        self.assertEqual(len(alert_start_minutes(first + recovery + second)), 2)

    def test_exactly_at_the_threshold_counts_as_high(self):
        # 900 of 1000 bytes is exactly ALERT_RATIO.
        samples = [MemorySample(minute, 900, 0, 1000) for minute in range(SUSTAINED_SAMPLES)]
        self.assertEqual(ALERT_RATIO, 0.90)
        self.assertEqual(len(alert_start_minutes(samples)), 1)

if __name__ == "__main__":
    unittest.main()
