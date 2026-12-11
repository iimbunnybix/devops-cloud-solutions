import unittest

from solution import (BOOT_DEADLINE_SECONDS, GroupState, Instance, naive_should_terminate,
                      run_group, should_terminate)

SLOW_BOOT_SECONDS = 150
THIRTY_MINUTES = 30 * 60
DESIRED = 4


def run_naive(boot_seconds: int | None) -> GroupState:
    return run_group(GroupState(DESIRED, boot_seconds), naive_should_terminate,
                     THIRTY_MINUTES, use_loop_breaker=False)


def run_fixed(boot_seconds: int | None) -> GroupState:
    return run_group(GroupState(DESIRED, boot_seconds), should_terminate,
                     THIRTY_MINUTES, use_loop_breaker=True)


class ReproduceProblem(unittest.TestCase):
    def test_slow_booting_instances_never_become_healthy(self):
        state = run_naive(SLOW_BOOT_SECONDS)
        self.assertEqual(state.healthy_count(THIRTY_MINUTES), 0)

    def test_group_keeps_replacing_instances_forever(self):
        state = run_naive(SLOW_BOOT_SECONDS)
        self.assertGreater(state.terminated_before_healthy, 50)

    def test_fast_booting_instances_were_fine(self):
        state = run_naive(boot_seconds=40)
        self.assertEqual(state.healthy_count(THIRTY_MINUTES), DESIRED)


class FixReadinessAndLoopBreaker(unittest.TestCase):
    def test_slow_booting_instances_reach_full_capacity(self):
        state = run_fixed(SLOW_BOOT_SECONDS)
        self.assertEqual(state.healthy_count(THIRTY_MINUTES), DESIRED)
        self.assertEqual(state.terminated_before_healthy, 0)

    def test_instance_that_never_boots_is_replaced_at_the_deadline(self):
        instance = Instance(1, launched_at=0, boot_seconds=None)
        self.assertFalse(should_terminate(instance, BOOT_DEADLINE_SECONDS - 10))
        self.assertTrue(should_terminate(instance, BOOT_DEADLINE_SECONDS))

    def test_healthy_instance_that_starts_failing_is_replaced(self):
        instance = Instance(1, launched_at=0, boot_seconds=10)
        self.assertFalse(should_terminate(instance, 20))
        instance.boot_seconds = None  # the process crashed
        results = [should_terminate(instance, now) for now in (30, 40, 50)]
        self.assertEqual(results, [False, False, True])

    def test_broken_image_pauses_replacement_and_alerts(self):
        state = run_fixed(boot_seconds=None)
        self.assertTrue(state.replacement_paused)
        self.assertEqual(len(state.alerts), 1)
        self.assertEqual(state.terminated_before_healthy, DESIRED)

    def test_broken_image_without_loop_breaker_churns(self):
        state = run_naive(boot_seconds=None)
        self.assertFalse(state.replacement_paused)
        self.assertGreater(state.terminated_before_healthy, 50)


if __name__ == "__main__":
    unittest.main()
