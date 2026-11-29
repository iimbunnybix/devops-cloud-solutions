import unittest

from solution import (MAX_ROLLOUT_TICKS, naive_batch_size, naive_rollout, plan_rollout,
                      safe_rollout)

WEB_POOL_HOSTS = 40
ADMIN_POOL_HOSTS = 3


class ReproduceProblem(unittest.TestCase):
    def test_large_pool_deploys_fine(self):
        result = naive_rollout(WEB_POOL_HOSTS)
        self.assertTrue(result.completed)
        self.assertEqual(result.ticks_used, 4)

    def test_small_pool_batch_truncates_to_zero(self):
        self.assertEqual(naive_batch_size(ADMIN_POOL_HOSTS, 25), 0)

    def test_small_pool_never_gets_the_new_build(self):
        result = naive_rollout(ADMIN_POOL_HOSTS)
        self.assertFalse(result.completed)
        self.assertEqual(result.hosts_on_new_build, 0)
        self.assertEqual(result.ticks_used, MAX_ROLLOUT_TICKS)


class FixMinimumOneHost(unittest.TestCase):
    def test_small_pool_completes_one_host_at_a_time(self):
        result = safe_rollout(ADMIN_POOL_HOSTS)
        self.assertTrue(result.completed)
        self.assertEqual(result.ticks_used, 3)
        self.assertEqual(result.lowest_serving_hosts, 2)

    def test_large_pool_plan_is_unchanged(self):
        self.assertEqual(plan_rollout(WEB_POOL_HOSTS).batch_size, 10)
        self.assertEqual(safe_rollout(WEB_POOL_HOSTS).ticks_used, 4)

    def test_every_pool_size_from_1_to_100_completes(self):
        for pool_size in range(1, 101):
            with self.subTest(pool_size=pool_size):
                self.assertTrue(safe_rollout(pool_size).completed)

    def test_single_host_pool_uses_surge_and_never_goes_dark(self):
        plan = plan_rollout(1)
        self.assertTrue(plan.surge)
        self.assertEqual(safe_rollout(1).lowest_serving_hosts, 1)

    def test_multi_host_pool_does_not_surge(self):
        self.assertFalse(plan_rollout(ADMIN_POOL_HOSTS).surge)

    def test_zero_percent_is_rejected(self):
        with self.assertRaises(ValueError):
            plan_rollout(WEB_POOL_HOSTS, 0)

    def test_over_one_hundred_percent_is_rejected(self):
        with self.assertRaises(ValueError):
            plan_rollout(WEB_POOL_HOSTS, 150)

    def test_empty_pool_is_rejected(self):
        with self.assertRaises(ValueError):
            plan_rollout(0)


if __name__ == "__main__":
    unittest.main()
