import unittest

from solution import (BAKE_MINUTES, MAX_FIRST_WAVE_SHARE, naive_push_everywhere,
                      staged_rollout, validate_waves)

REQUESTS_PER_MINUTE = 50_000
# Time until a human noticed the global outage and pushed the old config again.
HUMAN_DETECTION_MINUTES = 15
TRAFFIC_SHARE = {
    "ap-southeast": 0.04, "sa-east": 0.06, "us-west": 0.15,
    "ap-south": 0.20, "eu-west": 0.25, "us-east": 0.30,
}
WAVES = [["ap-southeast"], ["sa-east", "us-west"], ["ap-south", "eu-west", "us-east"]]
OLD = "routes-v41"
GOOD = "routes-v42"
BAD_EVERYWHERE = "routes-v42-bad-regex"
BAD_IN_AP_SOUTH = "routes-v42-locale-bug"
NORMAL_ERROR_RATE = 0.001
BROKEN_ERROR_RATE = 0.9


class FakeFleet:
    """Six regions on a fake clock; counts failed requests minute by minute."""

    def __init__(self) -> None:
        self.configs = {region: OLD for region in TRAFFIC_SHARE}
        self.baseline = {region: NORMAL_ERROR_RATE for region in TRAFFIC_SHARE}
        self.minutes = 0
        self.failed_requests = 0.0
        self.noisy_minutes: dict[int, str] = {}
        self.history: list[tuple[int, str, str]] = []

    def current_config(self, region: str) -> str:
        return self.configs[region]

    def apply(self, region: str, config: str) -> None:
        self.configs[region] = config
        self.history.append((self.minutes, region, config))

    def error_rate(self, region: str) -> float:
        config = self.configs[region]
        if config == BAD_EVERYWHERE:
            return BROKEN_ERROR_RATE
        if config == BAD_IN_AP_SOUTH and region == "ap-south":
            return BROKEN_ERROR_RATE
        if self.noisy_minutes.get(self.minutes) == region:
            return 0.5
        return self.baseline[region]

    def wait_one_minute(self) -> None:
        self.minutes += 1
        for region, share in TRAFFIC_SHARE.items():
            self.failed_requests += share * REQUESTS_PER_MINUTE * self.error_rate(region)

    def extra_failures(self) -> int:
        """Failed requests beyond what the fleet fails on a normal day."""
        normal = self.minutes * REQUESTS_PER_MINUTE * NORMAL_ERROR_RATE
        return round(self.failed_requests - normal)


def wait(fleet: FakeFleet, minutes: int) -> None:
    for _ in range(minutes):
        fleet.wait_one_minute()


class ReproduceGlobalOutage(unittest.TestCase):
    def test_bad_config_breaks_every_region_at_the_same_moment(self):
        fleet = FakeFleet()
        naive_push_everywhere(fleet, list(TRAFFIC_SHARE), BAD_EVERYWHERE)
        broken = [r for r in TRAFFIC_SHARE if fleet.error_rate(r) == BROKEN_ERROR_RATE]
        self.assertEqual(sorted(broken), sorted(TRAFFIC_SHARE))

    def test_global_outage_fails_hundreds_of_thousands_of_requests(self):
        fleet = FakeFleet()
        naive_push_everywhere(fleet, list(TRAFFIC_SHARE), BAD_EVERYWHERE)
        wait(fleet, HUMAN_DETECTION_MINUTES)
        self.assertEqual(fleet.extra_failures(), 674_250)


class FixWithStagedRollout(unittest.TestCase):
    def test_bad_config_is_stopped_in_the_first_wave(self):
        fleet = FakeFleet()
        result = staged_rollout(fleet, WAVES, TRAFFIC_SHARE, BAD_EVERYWHERE)
        self.assertFalse(result.completed)
        self.assertEqual(result.halted_in_wave, 1)
        self.assertEqual(result.changed_regions, ["ap-southeast"])

    def test_bad_config_costs_only_a_small_fraction_of_the_failures(self):
        fleet = FakeFleet()
        staged_rollout(fleet, WAVES, TRAFFIC_SHARE, BAD_EVERYWHERE)
        self.assertEqual(fleet.minutes, 2)
        self.assertEqual(fleet.extra_failures(), 3_596)

    def test_every_region_runs_its_old_config_after_a_halt(self):
        fleet = FakeFleet()
        staged_rollout(fleet, WAVES, TRAFFIC_SHARE, BAD_EVERYWHERE)
        self.assertEqual(set(fleet.configs.values()), {OLD})

    def test_good_config_reaches_every_region_after_baking_each_wave(self):
        fleet = FakeFleet()
        result = staged_rollout(fleet, WAVES, TRAFFIC_SHARE, GOOD)
        self.assertTrue(result.completed)
        self.assertEqual(set(fleet.configs.values()), {GOOD})
        self.assertEqual(result.minutes_taken, len(WAVES) * BAKE_MINUTES)

    def test_region_specific_bug_rolls_back_all_regions_changed_so_far(self):
        fleet = FakeFleet()
        result = staged_rollout(fleet, WAVES, TRAFFIC_SHARE, BAD_IN_AP_SOUTH)
        self.assertEqual(result.halted_in_wave, 3)
        self.assertEqual(len(result.rolled_back_regions), len(TRAFFIC_SHARE))
        self.assertEqual(set(fleet.configs.values()), {OLD})

    def test_each_region_gets_back_its_own_previous_version(self):
        fleet = FakeFleet()
        fleet.configs["us-west"] = "routes-v40"
        staged_rollout(fleet, WAVES, TRAFFIC_SHARE, BAD_IN_AP_SOUTH)
        self.assertEqual(fleet.configs["us-west"], "routes-v40")
        self.assertEqual(fleet.configs["us-east"], OLD)

    def test_one_noisy_minute_does_not_roll_back_a_good_change(self):
        fleet = FakeFleet()
        fleet.noisy_minutes = {3: "ap-southeast"}
        result = staged_rollout(fleet, WAVES, TRAFFIC_SHARE, GOOD)
        self.assertTrue(result.completed)

    def test_region_with_usual_errors_is_compared_with_its_own_baseline(self):
        fleet = FakeFleet()
        fleet.baseline["sa-east"] = 0.05
        result = staged_rollout(fleet, WAVES, TRAFFIC_SHARE, GOOD)
        self.assertTrue(result.completed)


class WavePlanValidation(unittest.TestCase):
    def test_plan_that_skips_a_region_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_waves(WAVES[:2], TRAFFIC_SHARE)

    def test_plan_that_repeats_a_region_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_waves(WAVES + [["us-east"]], TRAFFIC_SHARE)

    def test_first_wave_bigger_than_the_limit_is_rejected(self):
        big_first = [["us-east"], ["ap-southeast", "sa-east", "us-west"], ["ap-south", "eu-west"]]
        self.assertGreater(TRAFFIC_SHARE["us-east"], MAX_FIRST_WAVE_SHARE)
        with self.assertRaises(ValueError):
            validate_waves(big_first, TRAFFIC_SHARE)

    def test_empty_wave_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_waves([["ap-southeast"], []], TRAFFIC_SHARE)

    def test_invalid_plan_changes_nothing(self):
        fleet = FakeFleet()
        with self.assertRaises(ValueError):
            staged_rollout(fleet, WAVES[:2], TRAFFIC_SHARE, BAD_EVERYWHERE)
        self.assertEqual(fleet.history, [])


if __name__ == "__main__":
    unittest.main()
