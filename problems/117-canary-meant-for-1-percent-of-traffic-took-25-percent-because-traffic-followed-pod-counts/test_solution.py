import unittest

from solution import (CANARY, NaiveRoundRobinBalancer, WeightedCanaryRouter,
                      make_pods, naive_canary_share, requests_per_version, send_requests)

ONE_PERCENT = 100          # basis points
REQUEST_COUNT = 10_000


def canary_requests(balancer) -> int:
    return requests_per_version(send_requests(balancer, REQUEST_COUNT))[CANARY]


class ReproduceProblem(unittest.TestCase):
    def test_one_canary_next_to_three_stable_pods_gets_a_quarter_of_traffic(self):
        balancer = NaiveRoundRobinBalancer(make_pods(stable_count=3, canary_count=1))
        self.assertEqual(canary_requests(balancer), 2500)

    def test_canary_share_depends_on_fleet_size(self):
        self.assertAlmostEqual(naive_canary_share(20, 1), 1 / 21)
        self.assertAlmostEqual(naive_canary_share(99, 1), 0.01)


class FixWeightedRouting(unittest.TestCase):
    def test_one_percent_weight_sends_exactly_one_percent_with_three_stable_pods(self):
        router = WeightedCanaryRouter(make_pods(3, 1), ONE_PERCENT)
        self.assertEqual(canary_requests(router), 100)

    def test_share_does_not_change_with_pod_counts(self):
        for stable_count, canary_count in [(2, 1), (3, 1), (20, 1), (5, 5), (1, 4)]:
            with self.subTest(stable=stable_count, canary=canary_count):
                router = WeightedCanaryRouter(make_pods(stable_count, canary_count), ONE_PERCENT)
                self.assertEqual(canary_requests(router), 100)

    def test_canary_requests_are_spread_evenly_over_canary_pods(self):
        router = WeightedCanaryRouter(make_pods(3, 2), 1000)
        per_pod = send_requests(router, REQUEST_COUNT)
        self.assertEqual(per_pod["canary-0"], 500)
        self.assertEqual(per_pod["canary-1"], 500)

    def test_stable_requests_are_spread_evenly_over_stable_pods(self):
        router = WeightedCanaryRouter(make_pods(3, 1), ONE_PERCENT)
        per_pod = send_requests(router, REQUEST_COUNT)
        self.assertEqual([per_pod[f"stable-{i}"] for i in range(3)], [3300, 3300, 3300])

    def test_zero_weight_sends_no_traffic_to_canary(self):
        router = WeightedCanaryRouter(make_pods(3, 1), 0)
        self.assertEqual(canary_requests(router), 0)

    def test_full_weight_sends_all_traffic_to_canary(self):
        router = WeightedCanaryRouter(make_pods(3, 1), 10_000)
        self.assertEqual(canary_requests(router), REQUEST_COUNT)

    def test_canary_requests_are_evenly_spaced_not_bunched(self):
        router = WeightedCanaryRouter(make_pods(3, 1), ONE_PERCENT)
        versions = [router.choose_version() for _ in range(300)]
        canary_positions = [i for i, version in enumerate(versions) if version == CANARY]
        self.assertEqual(canary_positions, [99, 199, 299])

    def test_weight_without_canary_pods_is_rejected(self):
        with self.assertRaises(ValueError):
            WeightedCanaryRouter(make_pods(3, 0), ONE_PERCENT)

    def test_weight_outside_range_is_rejected(self):
        with self.assertRaises(ValueError):
            WeightedCanaryRouter(make_pods(3, 1), 10_001)


if __name__ == "__main__":
    unittest.main()
