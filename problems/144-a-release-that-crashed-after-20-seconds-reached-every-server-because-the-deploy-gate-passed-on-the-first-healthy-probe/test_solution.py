import unittest

from solution import (SOAK_SECONDS, FakeClock, Instance, Release, healthy_fraction,
                      naive_rolling_deploy, rolling_deploy, soak)

FLEET_SIZE = 10
STABLE = Release("v41")
CRASHES_AFTER_20S = Release("v42", crash_after_seconds=20.0)
CRASHES_AFTER_19S = Release("v42", crash_after_seconds=19.0)
GOOD = Release("v43")


def make_fleet() -> list[Instance]:
    return [Instance(f"web-{index}", STABLE) for index in range(FLEET_SIZE)]


def versions(fleet: list[Instance]) -> set[str]:
    return {instance.release.version for instance in fleet}


class ReproduceProblem(unittest.TestCase):
    def test_crashing_release_reaches_every_server(self):
        fleet, clock = make_fleet(), FakeClock()
        result = naive_rolling_deploy(fleet, CRASHES_AFTER_20S, clock)
        self.assertEqual(result.status, "completed")
        self.assertEqual(versions(fleet), {"v42"})

    def test_whole_rollout_finishes_before_the_first_crash_is_visible(self):
        fleet, clock = make_fleet(), FakeClock()
        naive_rolling_deploy(fleet, CRASHES_AFTER_20S, clock)
        self.assertEqual(clock.now, 20.0)  # 10 servers x one 2-second probe

    def test_every_server_is_down_a_third_of_the_time_afterwards(self):
        fleet, clock = make_fleet(), FakeClock()
        naive_rolling_deploy(fleet, CRASHES_AFTER_20S, clock)
        fraction = healthy_fraction(fleet[0], start=clock.now, seconds=300)
        self.assertAlmostEqual(fraction, 2 / 3, places=2)


class FixSoakGate(unittest.TestCase):
    def test_crashing_release_is_stopped_on_the_first_server(self):
        fleet, clock = make_fleet(), FakeClock()
        result = rolling_deploy(fleet, CRASHES_AFTER_20S, clock)
        self.assertEqual(result.status, "rolled_back")
        self.assertEqual(result.failed_instance, "web-0")
        self.assertEqual(result.updated, [])

    def test_failed_server_is_back_on_the_previous_release(self):
        fleet, clock = make_fleet(), FakeClock()
        rolling_deploy(fleet, CRASHES_AFTER_20S, clock)
        self.assertEqual(versions(fleet), {"v41"})
        self.assertTrue(fleet[0].is_healthy(clock.now + 100))

    def test_crash_is_detected_at_the_probe_after_it_happens(self):
        fleet, clock = make_fleet(), FakeClock()
        rolling_deploy(fleet, CRASHES_AFTER_20S, clock)
        self.assertEqual(clock.now, 20.0)

    def test_good_release_reaches_every_server(self):
        fleet, clock = make_fleet(), FakeClock()
        result = rolling_deploy(fleet, GOOD, clock)
        self.assertEqual(result.status, "completed")
        self.assertEqual(len(result.updated), FLEET_SIZE)
        self.assertEqual(versions(fleet), {"v43"})

    def test_good_release_takes_one_soak_period_per_server(self):
        fleet, clock = make_fleet(), FakeClock()
        rolling_deploy(fleet, GOOD, clock)
        self.assertEqual(clock.now, FLEET_SIZE * SOAK_SECONDS)


class FixRestartDetection(unittest.TestCase):
    def test_restart_between_probes_is_invisible_to_health_probes(self):
        # Crashes at 19 s and is back 1 s later, so the probes at 18 s and 20 s both pass.
        instance = Instance("web-0", CRASHES_AFTER_19S, restart_seconds=1.0)
        self.assertTrue(instance.is_healthy(18.0))
        self.assertTrue(instance.is_healthy(20.0))
        self.assertEqual(instance.restart_count(20.0), 1)

    def test_restart_between_probes_fails_the_soak(self):
        instance = Instance("web-0", CRASHES_AFTER_19S, restart_seconds=1.0)
        self.assertFalse(soak(instance, FakeClock()))

    def test_stable_instance_passes_the_soak(self):
        self.assertTrue(soak(Instance("web-0", GOOD), FakeClock()))


if __name__ == "__main__":
    unittest.main()
