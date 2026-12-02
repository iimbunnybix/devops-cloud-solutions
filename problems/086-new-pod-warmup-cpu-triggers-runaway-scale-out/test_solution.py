import unittest

from solution import (WARMUP_MINUTES, Limits, PodSample, fixed_desired_pods, naive_desired_pods,
                      pod_cpu_samples, simulate)

LIMITS = Limits(min_pods=2, max_pods=50)
START_PODS = 10
NORMAL_RPM = 6_000
SURGE_RPM = 9_000
# 9,000 requests/min at 1,000 per pod and a 60% CPU target needs 15 pods.
PODS_NEEDED_FOR_SURGE = 15


def surge_traffic() -> list[int]:
    """Ten quiet minutes, then a 50% traffic increase that lasts 50 minutes."""
    return [NORMAL_RPM] * 10 + [SURGE_RPM] * 50


def warm(count: int, cpu: float) -> list[PodSample]:
    return [PodSample(WARMUP_MINUTES + 5, cpu) for _ in range(count)]


def warming(count: int) -> list[PodSample]:
    return [PodSample(0, 1.0) for _ in range(count)]


class ReproduceProblem(unittest.TestCase):
    def test_warming_pods_raise_the_average_and_trigger_another_scale_up(self):
        samples = warm(10, 0.9) + warming(5)
        self.assertEqual(naive_desired_pods(samples, LIMITS), 24)

    def test_one_traffic_surge_scales_the_fleet_to_its_maximum(self):
        history = simulate(surge_traffic(), naive_desired_pods, LIMITS, START_PODS)
        self.assertEqual(history.peak(), LIMITS.max_pods)
        self.assertEqual(history.pods[-1], PODS_NEEDED_FOR_SURGE)


class FixIgnoreInitializingPods(unittest.TestCase):
    def test_warming_pods_do_not_change_the_decision(self):
        samples = warm(10, 0.9) + warming(5)
        self.assertEqual(fixed_desired_pods(samples, LIMITS), PODS_NEEDED_FOR_SURGE)

    def test_surge_scales_once_to_the_needed_size(self):
        history = simulate(surge_traffic(), fixed_desired_pods, LIMITS, START_PODS)
        self.assertEqual(history.peak(), PODS_NEEDED_FOR_SURGE)
        self.assertEqual(history.pods[-1], PODS_NEEDED_FOR_SURGE)

    def test_steady_traffic_keeps_the_fleet_steady(self):
        history = simulate([NORMAL_RPM] * 20, fixed_desired_pods, LIMITS, START_PODS)
        self.assertEqual(set(history.pods), {START_PODS})

    def test_traffic_drop_still_scales_down(self):
        traffic = [NORMAL_RPM] * 5 + [3_000] * 10
        history = simulate(traffic, fixed_desired_pods, LIMITS, START_PODS)
        self.assertEqual(history.pods[-1], 5)


class FixEdgeCases(unittest.TestCase):
    def test_fleet_of_only_new_pods_keeps_its_size(self):
        self.assertEqual(fixed_desired_pods(warming(8), LIMITS), 8)

    def test_scale_down_never_removes_pods_still_warming(self):
        samples = warm(2, 0.1) + warming(6)
        self.assertEqual(fixed_desired_pods(samples, LIMITS), 6)

    def test_warming_pods_get_no_traffic(self):
        samples = pod_cpu_samples([0, WARMUP_MINUTES, WARMUP_MINUTES], 1_000)
        self.assertEqual([sample.cpu for sample in samples], [1.0, 0.5, 0.5])

    def test_desired_size_respects_the_maximum(self):
        self.assertEqual(fixed_desired_pods(warm(40, 1.0), LIMITS), LIMITS.max_pods)


if __name__ == "__main__":
    unittest.main()
