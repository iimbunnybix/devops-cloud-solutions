import random
import unittest

from solution import (MAX_DELAY_S, CappedBackoff, UncappedBackoff,
                      fleet_seconds_offline_after_recovery, reconnect_time, summarize)

AGENT_COUNT = 1000
TWO_HOUR_OUTAGE_S = 2 * 3600
SHORT_BLIP_S = 10
SEED = 42
ONE_HOUR_S = 3600


def fleet_summary(make_backoff) -> dict[str, float]:
    """Median/max extra offline time for the fleet after a 2-hour outage."""
    extra = fleet_seconds_offline_after_recovery(make_backoff, AGENT_COUNT,
                                                 TWO_HOUR_OUTAGE_S, SEED)
    return summarize(extra)


def blip_after_long_outage(backoff) -> float:
    """Seconds offline after a 10 s blip that follows a 2-hour outage."""
    reconnected_at = reconnect_time(backoff, 0.0, TWO_HOUR_OUTAGE_S)
    blip_start = reconnected_at + ONE_HOUR_S
    back_at = reconnect_time(backoff, blip_start, blip_start + SHORT_BLIP_S)
    return back_at - (blip_start + SHORT_BLIP_S)


class ReproduceProblem(unittest.TestCase):
    def test_half_the_fleet_stays_offline_close_to_an_hour_after_recovery(self):
        summary = fleet_summary(UncappedBackoff)
        self.assertGreater(summary["median"], 0.9 * ONE_HOUR_S)

    def test_slowest_agent_reconnects_hours_after_recovery(self):
        summary = fleet_summary(UncappedBackoff)
        self.assertGreater(summary["max"], 8 * ONE_HOUR_S)

    def test_no_reset_makes_a_later_short_blip_last_far_longer(self):
        offline = blip_after_long_outage(UncappedBackoff(random.Random(SEED)))
        self.assertGreater(offline, 10 * MAX_DELAY_S)


class FixCappedResettingBackoff(unittest.TestCase):
    def test_every_agent_reconnects_within_the_cap_after_recovery(self):
        summary = fleet_summary(CappedBackoff)
        self.assertLessEqual(summary["max"], MAX_DELAY_S)

    def test_median_agent_reconnects_within_a_minute(self):
        self.assertLess(fleet_summary(CappedBackoff)["median"], MAX_DELAY_S)

    def test_delay_never_exceeds_the_cap(self):
        backoff = CappedBackoff(random.Random(SEED))
        for _attempt in range(2000):
            self.assertLessEqual(backoff.next_delay(), MAX_DELAY_S)

    def test_success_resets_the_backoff_to_the_base_delay(self):
        backoff = CappedBackoff(random.Random(SEED))
        reconnect_time(backoff, 0.0, TWO_HOUR_OUTAGE_S)
        self.assertEqual(backoff.current_ceiling(), 1.0)

    def test_short_blip_after_long_outage_is_short(self):
        offline = blip_after_long_outage(CappedBackoff(random.Random(SEED)))
        # Back to small, growing waits: well under half the cap.
        self.assertLess(offline, MAX_DELAY_S / 2)

    def test_jitter_spreads_reconnects_instead_of_lock_step(self):
        extra = fleet_seconds_offline_after_recovery(CappedBackoff, AGENT_COUNT,
                                                     TWO_HOUR_OUTAGE_S, SEED)
        distinct_seconds = {int(value) for value in extra}
        self.assertGreater(len(distinct_seconds), 50)

    def test_agent_connects_immediately_when_control_plane_is_up(self):
        backoff = CappedBackoff(random.Random(SEED))
        self.assertEqual(reconnect_time(backoff, 100.0, 100.0), 100.0)

    def test_cap_below_base_delay_is_rejected(self):
        with self.assertRaises(ValueError):
            CappedBackoff(random.Random(SEED), max_delay=0.5)


if __name__ == "__main__":
    unittest.main()
