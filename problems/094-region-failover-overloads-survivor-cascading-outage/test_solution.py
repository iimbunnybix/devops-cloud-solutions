import unittest

from solution import (FAILOVER_TARGET_UTILIZATION, Region, apply_plan, capacity_plan,
                      naive_capacity_ok, route_traffic, simulate_cascade)

RPS_PER_INSTANCE = 50
FAILOVER_ORDER = {
    "us-east": ["us-west", "eu-west"],
    "us-west": ["us-east", "eu-west"],
    "eu-west": ["us-east", "us-west"],
}


def make_regions() -> list[Region]:
    """Three regions, each at 65% of its own capacity at peak."""
    return [
        Region("us-east", instances=20, rps_per_instance=RPS_PER_INSTANCE, peak_rps=650),
        Region("us-west", instances=12, rps_per_instance=RPS_PER_INSTANCE, peak_rps=390),
        Region("eu-west", instances=16, rps_per_instance=RPS_PER_INSTANCE, peak_rps=520),
    ]


def plan_by_name(regions: list[Region]) -> dict:
    return {plan.name: plan for plan in capacity_plan(regions, FAILOVER_ORDER)}


class ReproduceCascadingFailover(unittest.TestCase):
    def test_old_check_says_every_region_has_enough_capacity(self):
        self.assertTrue(naive_capacity_ok(make_regions()))

    def test_losing_us_east_sends_all_its_users_to_us_west(self):
        load, unserved = route_traffic(make_regions(), FAILOVER_ORDER, {"us-east"})
        self.assertEqual(load, {"us-west": 1040, "eu-west": 520})
        self.assertEqual(unserved, 0)

    def test_us_west_is_pushed_to_173_percent_of_capacity(self):
        load, _ = route_traffic(make_regions(), FAILOVER_ORDER, {"us-east"})
        self.assertEqual(round(load["us-west"] / 600 * 100), 173)

    def test_one_region_outage_cascades_into_a_global_outage(self):
        down = simulate_cascade(make_regions(), FAILOVER_ORDER, "us-east")
        self.assertEqual(down, {"us-east", "us-west", "eu-west"})


class FixWithFailoverAwarePlanning(unittest.TestCase):
    def test_plan_finds_each_regions_worst_failure(self):
        plans = plan_by_name(make_regions())
        self.assertEqual((plans["us-east"].worst_case_rps, plans["us-east"].worst_case_lost_region),
                         (1170, "eu-west"))
        self.assertEqual((plans["us-west"].worst_case_rps, plans["us-west"].worst_case_lost_region),
                         (1040, "us-east"))

    def test_plan_adds_instances_where_failover_traffic_lands(self):
        plans = plan_by_name(make_regions())
        self.assertEqual(plans["us-east"].required_instances, 28)
        self.assertEqual(plans["us-west"].required_instances, 25)
        self.assertEqual(plans["eu-west"].extra_instances, 0)

    def test_region_that_never_receives_failover_is_not_shrunk(self):
        plans = plan_by_name(make_regions())
        self.assertEqual(plans["eu-west"].worst_case_lost_region, None)
        self.assertEqual(plans["eu-west"].required_instances, 16)

    def test_after_resizing_any_single_region_loss_stays_contained(self):
        resized = apply_plan(make_regions(), capacity_plan(make_regions(), FAILOVER_ORDER))
        for lost in FAILOVER_ORDER:
            with self.subTest(lost=lost):
                self.assertEqual(simulate_cascade(resized, FAILOVER_ORDER, lost), {lost})

    def test_after_resizing_survivors_stay_under_the_target(self):
        resized = apply_plan(make_regions(), capacity_plan(make_regions(), FAILOVER_ORDER))
        capacity = {region.name: region.capacity_rps for region in resized}
        for lost in FAILOVER_ORDER:
            load, _ = route_traffic(resized, FAILOVER_ORDER, {lost})
            for name, rps in load.items():
                self.assertLessEqual(rps / capacity[name], FAILOVER_TARGET_UTILIZATION)


class EdgeCases(unittest.TestCase):
    def test_traffic_with_no_healthy_backup_is_reported_as_unserved(self):
        _, unserved = route_traffic(make_regions(), {"us-east": ["us-west"], "us-west": ["eu-west"]},
                                    {"us-east", "us-west"})
        self.assertEqual(unserved, 650)

    def test_backup_list_skips_regions_that_are_also_down(self):
        load, _ = route_traffic(make_regions(), FAILOVER_ORDER, {"us-east", "us-west"})
        self.assertEqual(load, {"eu-west": 1560})

    def test_old_check_fails_a_region_already_over_the_alert_line(self):
        regions = [Region("solo", instances=10, rps_per_instance=50, peak_rps=400)]
        self.assertFalse(naive_capacity_ok(regions))


if __name__ == "__main__":
    unittest.main()
