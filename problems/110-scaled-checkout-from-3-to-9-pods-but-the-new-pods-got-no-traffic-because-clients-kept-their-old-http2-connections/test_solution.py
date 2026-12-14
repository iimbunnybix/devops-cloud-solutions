import random
import unittest

from solution import (AGE_JITTER_FRACTION, MAX_CONNECTION_AGE_SECONDS, Connection,
                      RoundRobinBalancer, connections_per_pod, jittered_max_age,
                      naive_open_connections, open_connections, recycle_expired)

CLIENTS = 30
OLD_PODS = [f"checkout-{index}" for index in range(3)]
ALL_PODS = [f"checkout-{index}" for index in range(9)]
NEW_PODS = ALL_PODS[3:]
SCALE_OUT_AT = 60.0
SEED = 7


def run(connections, balancer, rng, until: float) -> list[int]:
    """Scale out at SCALE_OUT_AT, recycle once per second; return reconnects per second."""
    reconnects_per_second = []
    for second in range(int(until) + 1):
        if second == SCALE_OUT_AT:
            balancer.set_pods(ALL_PODS)
        reconnects_per_second.append(recycle_expired(connections, balancer, float(second), rng))
    return reconnects_per_second


def fixed_fleet(until: float):
    rng = random.Random(SEED)
    balancer = RoundRobinBalancer(OLD_PODS)
    connections = open_connections(CLIENTS, balancer, 0.0, rng)
    reconnects = run(connections, balancer, rng, until)
    return connections, reconnects


class ReproduceProblem(unittest.TestCase):
    def setUp(self) -> None:
        rng = random.Random(SEED)
        balancer = RoundRobinBalancer(OLD_PODS)
        self.connections = naive_open_connections(CLIENTS, balancer, 0.0)
        run(self.connections, balancer, rng, until=3600.0)
        self.load = connections_per_pod(self.connections, ALL_PODS)

    def test_new_pods_get_no_connections_an_hour_after_scale_out(self):
        for pod in NEW_PODS:
            self.assertEqual(self.load[pod], 0)

    def test_old_pods_still_carry_every_connection(self):
        self.assertEqual([self.load[pod] for pod in OLD_PODS], [10, 10, 10])


class FixMaxConnectionAge(unittest.TestCase):
    def test_every_pod_gets_connections_after_one_max_age(self):
        connections, _ = fixed_fleet(until=MAX_CONNECTION_AGE_SECONDS * (1 + AGE_JITTER_FRACTION) + 1)
        load = connections_per_pod(connections, ALL_PODS)
        self.assertTrue(all(count >= 3 for count in load.values()), load)
        self.assertLessEqual(max(load.values()), 4)

    def test_nothing_moves_before_the_max_age(self):
        connections, reconnects = fixed_fleet(until=MAX_CONNECTION_AGE_SECONDS - 1)
        self.assertEqual(sum(reconnects), 0)
        self.assertEqual(connections_per_pod(connections, ALL_PODS)["checkout-3"], 0)

    def test_jitter_spreads_reconnects_over_many_seconds(self):
        _, reconnects = fixed_fleet(until=400.0)
        self.assertLessEqual(max(reconnects), 3)
        self.assertGreaterEqual(sum(1 for count in reconnects if count > 0), 15)

    def test_without_jitter_every_client_reconnects_in_the_same_second(self):
        balancer = RoundRobinBalancer(OLD_PODS)
        connections = [Connection(cid, balancer.pick(), 0.0, MAX_CONNECTION_AGE_SECONDS)
                       for cid in range(CLIENTS)]
        reconnects = run(connections, balancer, random.Random(SEED), until=400.0)
        self.assertEqual(max(reconnects), CLIENTS)


class FixJitteredAge(unittest.TestCase):
    def test_age_stays_within_the_jitter_band(self):
        rng = random.Random(SEED)
        for _ in range(1000):
            age = jittered_max_age(rng)
            self.assertGreaterEqual(age, MAX_CONNECTION_AGE_SECONDS)
            self.assertLessEqual(age, MAX_CONNECTION_AGE_SECONDS * (1 + AGE_JITTER_FRACTION))

    def test_balancer_uses_pods_added_after_construction(self):
        balancer = RoundRobinBalancer(OLD_PODS)
        balancer.set_pods(ALL_PODS)
        self.assertEqual([balancer.pick() for _ in range(9)], ALL_PODS)


if __name__ == "__main__":
    unittest.main()
