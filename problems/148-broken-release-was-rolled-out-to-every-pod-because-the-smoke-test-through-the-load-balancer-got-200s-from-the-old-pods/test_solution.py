import unittest

from solution import (MAX_SMOKE_PROBES, FakeLoadBalancer, Pod, make_fleet, naive_smoke_test,
                      probe_new_instances, replace_pods, rolling_deploy, verified_smoke_test)

FLEET_SIZE = 10
FIRST_BATCH = 1
OLD_VERSION = "9f8e7d6"
NEW_COMMIT = "c0ffee1"
SEEDS = range(1000)
INCIDENT_SEED = 1   # a run where all five naive requests reached old pods


def deploy(smoke_test, seed: int, broken: bool, ready: bool = True):
    pods = make_fleet(FLEET_SIZE, OLD_VERSION)
    return rolling_deploy(pods, NEW_COMMIT, FIRST_BATCH, smoke_test, seed, broken, ready)


def completed_runs(smoke_test, broken: bool, ready: bool = True) -> int:
    return sum(1 for seed in SEEDS if deploy(smoke_test, seed, broken, ready).completed)


def fleet_after_first_batch(broken: bool, ready: bool = True) -> list[Pod]:
    pods = make_fleet(FLEET_SIZE, OLD_VERSION)
    replace_pods(pods, FIRST_BATCH, NEW_COMMIT, broken, ready)
    return pods


class ReproduceProblem(unittest.TestCase):
    def test_broken_release_passes_the_smoke_test_in_the_incident_run(self):
        outcome = deploy(naive_smoke_test, INCIDENT_SEED, broken=True)
        self.assertTrue(outcome.smoke.passed)

    def test_broken_release_then_reaches_every_pod(self):
        outcome = deploy(naive_smoke_test, INCIDENT_SEED, broken=True)
        self.assertEqual(outcome.new_pods, FLEET_SIZE)

    def test_broken_release_passes_in_most_seeded_runs(self):
        self.assertEqual(completed_runs(naive_smoke_test, broken=True), 604)

    def test_new_pod_that_never_becomes_ready_always_passes(self):
        self.assertEqual(completed_runs(naive_smoke_test, broken=False, ready=False), len(SEEDS))


class FixVerifyServedVersion(unittest.TestCase):
    def test_broken_release_is_stopped_in_every_seeded_run(self):
        self.assertEqual(completed_runs(verified_smoke_test, broken=True), 0)

    def test_stopped_rollout_leaves_only_the_first_batch_on_the_new_version(self):
        outcome = deploy(verified_smoke_test, INCIDENT_SEED, broken=True)
        self.assertEqual(outcome.new_pods, FIRST_BATCH)

    def test_failure_reason_names_the_new_version_and_its_status(self):
        outcome = deploy(verified_smoke_test, INCIDENT_SEED, broken=True)
        self.assertEqual(outcome.smoke.reason, f"new version {NEW_COMMIT} returned 500")

    def test_good_release_passes_in_every_seeded_run(self):
        self.assertEqual(completed_runs(verified_smoke_test, broken=False), len(SEEDS))

    def test_good_release_needs_at_most_138_probes_across_seeds(self):
        probes = [deploy(verified_smoke_test, seed, broken=False).smoke.probes for seed in SEEDS]
        self.assertEqual(max(probes), 138)
        self.assertLess(max(probes), MAX_SMOKE_PROBES)

    def test_release_whose_pods_never_become_ready_fails(self):
        outcome = deploy(verified_smoke_test, INCIDENT_SEED, broken=False, ready=False)
        self.assertFalse(outcome.completed)
        self.assertEqual(outcome.smoke.probes, MAX_SMOKE_PROBES)

    def test_old_version_answers_never_count_as_success(self):
        lb = FakeLoadBalancer(make_fleet(FLEET_SIZE, OLD_VERSION), seed=0)
        self.assertFalse(verified_smoke_test(lb, NEW_COMMIT).passed)

    def test_direct_probe_fails_a_broken_new_instance(self):
        result = probe_new_instances(fleet_after_first_batch(broken=True), NEW_COMMIT)
        self.assertFalse(result.passed)
        self.assertEqual(result.probes, 1)

    def test_direct_probe_passes_a_good_new_instance(self):
        self.assertTrue(probe_new_instances(fleet_after_first_batch(broken=False), NEW_COMMIT).passed)

    def test_direct_probe_fails_an_instance_that_is_not_ready(self):
        pods = fleet_after_first_batch(broken=False, ready=False)
        self.assertFalse(probe_new_instances(pods, NEW_COMMIT).passed)

    def test_direct_probe_fails_when_no_instance_runs_the_new_commit(self):
        self.assertFalse(probe_new_instances(make_fleet(FLEET_SIZE, OLD_VERSION), NEW_COMMIT).passed)


if __name__ == "__main__":
    unittest.main()
