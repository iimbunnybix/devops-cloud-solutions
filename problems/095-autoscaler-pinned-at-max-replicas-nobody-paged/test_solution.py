import math
import unittest

from solution import (DEFAULT_SUSTAIN_SECONDS, FIRING, MAX_SAMPLE_GAP_SECONDS, RESOLVED,
                      FakeClock, HpaSnapshot, SaturationAlert, is_saturated,
                      naive_cpu_alert, uncapped_desired_replicas)

MINUTE = 60
MAX_REPLICAS = 20
MIN_REPLICAS = 3
TARGET = 0.60
# A pod's worker pool fills up at about 85% CPU; requests beyond that queue
# instead of using more CPU, which is why the average never reached 90%.
POD_CPU_CEILING = 0.85
REQUESTS_PER_SECOND_PER_CORE = 100
NORMAL_DEMAND_CORES = 8
SURGE_DEMAND_CORES = 19


def snapshot_for_demand(demand_cores: float) -> HpaSnapshot:
    """What the HPA shows for a given CPU demand, after it has scaled as far as it may."""
    wanted = math.ceil(demand_cores / TARGET)
    replicas = min(MAX_REPLICAS, max(MIN_REPLICAS, wanted))
    utilisation = min(demand_cores / replicas, POD_CPU_CEILING)
    return HpaSnapshot(replicas, MAX_REPLICAS, utilisation, TARGET)


def queued_requests_per_minute(demand_cores: float, snapshot: HpaSnapshot) -> float:
    """Requests per minute the pods cannot serve and that pile up in the queue."""
    served_cores = snapshot.current_replicas * snapshot.cpu_utilisation
    return max(0.0, demand_cores - served_cores) * REQUESTS_PER_SECOND_PER_CORE * MINUTE


def surge_timeline() -> list[float]:
    """Demand per minute: 30 min normal, a 3-hour surge, then 30 min normal."""
    return [NORMAL_DEMAND_CORES] * 30 + [SURGE_DEMAND_CORES] * 180 + [NORMAL_DEMAND_CORES] * 30


def run_alert(demands: list[float]) -> list[tuple[int, str]]:
    """Feed one snapshot per minute; return (minute, event) for every alert change."""
    clock = FakeClock()
    alert = SaturationAlert(clock)
    events = []
    for minute, demand in enumerate(demands):
        event = alert.observe(snapshot_for_demand(demand))
        if event:
            events.append((minute, event))
        clock.advance(MINUTE)
    return events


def at_max(utilisation: float) -> HpaSnapshot:
    return HpaSnapshot(MAX_REPLICAS, MAX_REPLICAS, utilisation, TARGET)


class ReproduceSilentSaturation(unittest.TestCase):
    def test_surge_pins_the_deployment_at_max_replicas(self):
        snapshot = snapshot_for_demand(SURGE_DEMAND_CORES)
        self.assertEqual(snapshot.current_replicas, MAX_REPLICAS)
        self.assertEqual(uncapped_desired_replicas(snapshot), 29)

    def test_average_cpu_plateaus_below_the_old_page_threshold(self):
        self.assertAlmostEqual(snapshot_for_demand(SURGE_DEMAND_CORES).cpu_utilisation, 0.85)

    def test_old_cpu_alert_never_pages_during_the_three_hour_surge(self):
        pages = [naive_cpu_alert(snapshot_for_demand(demand)) for demand in surge_timeline()]
        self.assertFalse(any(pages))

    def test_backlog_grows_by_12000_requests_every_minute_of_the_surge(self):
        snapshot = snapshot_for_demand(SURGE_DEMAND_CORES)
        self.assertAlmostEqual(queued_requests_per_minute(SURGE_DEMAND_CORES, snapshot), 12_000)


class FixSaturationAlert(unittest.TestCase):
    def test_saturation_pages_fifteen_minutes_into_the_surge(self):
        events = run_alert(surge_timeline())
        self.assertEqual(events[0], (30 + 15, FIRING))

    def test_alert_pages_once_and_resolves_when_the_surge_ends(self):
        self.assertEqual(run_alert(surge_timeline()), [(45, FIRING), (210, RESOLVED)])

    def test_brief_touch_of_max_does_not_page(self):
        demands = [NORMAL_DEMAND_CORES] * 10 + [SURGE_DEMAND_CORES] * 5 + [NORMAL_DEMAND_CORES] * 10
        self.assertEqual(run_alert(demands), [])

    def test_saturation_just_shorter_than_the_window_does_not_page(self):
        sustain_minutes = DEFAULT_SUSTAIN_SECONDS // MINUTE
        demands = [SURGE_DEMAND_CORES] * sustain_minutes + [NORMAL_DEMAND_CORES]
        self.assertEqual(run_alert(demands), [])

    def test_saturation_exactly_as_long_as_the_window_pages(self):
        sustain_minutes = DEFAULT_SUSTAIN_SECONDS // MINUTE
        demands = [SURGE_DEMAND_CORES] * (sustain_minutes + 1)
        self.assertEqual(run_alert(demands), [(sustain_minutes, FIRING)])


class SaturationRules(unittest.TestCase):
    def test_at_max_with_cpu_at_target_is_not_saturated(self):
        self.assertFalse(is_saturated(at_max(TARGET)))

    def test_cpu_within_hpa_tolerance_of_target_is_not_saturated(self):
        self.assertFalse(is_saturated(at_max(0.65)))

    def test_high_cpu_below_max_is_not_saturated_because_hpa_can_still_scale(self):
        self.assertFalse(is_saturated(HpaSnapshot(12, MAX_REPLICAS, 0.85, TARGET)))

    def test_lowering_max_below_current_replicas_counts_as_at_max(self):
        self.assertTrue(is_saturated(HpaSnapshot(25, MAX_REPLICAS, 0.80, TARGET)))

    def test_zero_target_is_rejected(self):
        with self.assertRaises(ValueError):
            HpaSnapshot(5, MAX_REPLICAS, 0.5, 0.0)


class TimerEdgeCases(unittest.TestCase):
    def test_gap_in_samples_restarts_the_timer(self):
        clock = FakeClock()
        alert = SaturationAlert(clock)
        alert.observe(at_max(0.85))
        clock.advance(MAX_SAMPLE_GAP_SECONDS + DEFAULT_SUSTAIN_SECONDS)
        self.assertIsNone(alert.observe(at_max(0.85)))

    def test_raising_max_replicas_resolves_the_alert(self):
        clock = FakeClock()
        alert = SaturationAlert(clock, sustain_seconds=0)
        self.assertEqual(alert.observe(at_max(0.85)), FIRING)
        clock.advance(MINUTE)
        self.assertEqual(alert.observe(HpaSnapshot(20, 40, 0.85, TARGET)), RESOLVED)

    def test_firing_alert_does_not_repeat_while_saturation_continues(self):
        clock = FakeClock()
        alert = SaturationAlert(clock, sustain_seconds=0)
        alert.observe(at_max(0.85))
        clock.advance(MAX_SAMPLE_GAP_SECONDS * 2)
        self.assertIsNone(alert.observe(at_max(0.85)))


if __name__ == "__main__":
    unittest.main()
