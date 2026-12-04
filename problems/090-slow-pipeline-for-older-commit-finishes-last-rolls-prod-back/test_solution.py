import unittest

from solution import (RESULT_CONFLICT, RESULT_DEPLOYED, RESULT_SKIPPED_STALE,
                      Build, DeployedVersionStore, Pipeline, apply_plan,
                      incident_pipelines, naive_deploy, plan_deploy,
                      run_pipelines, safe_deploy)

RUNNING_BEFORE = Build(40, "z0")
OLDER = Build(41, "a1")
NEWER = Build(42, "b2")


def fresh_store() -> DeployedVersionStore:
    return DeployedVersionStore(RUNNING_BEFORE)


class ReproduceProblem(unittest.TestCase):
    def test_older_pipeline_finishes_after_the_newer_one(self):
        older, newer = incident_pipelines()
        self.assertEqual(newer.deploy_minute(), 11)
        self.assertEqual(older.deploy_minute(), 14)

    def test_last_finishing_pipeline_rolls_production_back(self):
        store = fresh_store()
        run_pipelines(store, incident_pipelines(), deploy_step=naive_deploy)
        self.assertEqual(store.current, OLDER)

    def test_both_naive_deploys_report_success(self):
        results = run_pipelines(fresh_store(), incident_pipelines(), deploy_step=naive_deploy)
        self.assertEqual(results, {"b2": RESULT_DEPLOYED, "a1": RESULT_DEPLOYED})


class FixWithSequenceCompareAndSet(unittest.TestCase):
    def test_newest_build_stays_in_production(self):
        store = fresh_store()
        run_pipelines(store, incident_pipelines())
        self.assertEqual(store.current, NEWER)

    def test_stale_deploy_is_reported_as_skipped(self):
        results = run_pipelines(fresh_store(), incident_pipelines())
        self.assertEqual(results["a1"], RESULT_SKIPPED_STALE)

    def test_pipelines_finishing_in_order_deploy_both(self):
        in_order = [Pipeline(OLDER, 0, (5,)), Pipeline(NEWER, 2, (5,))]
        store = fresh_store()
        results = run_pipelines(store, in_order)
        self.assertEqual(results, {"a1": RESULT_DEPLOYED, "b2": RESULT_DEPLOYED})
        self.assertEqual(store.history, [RUNNING_BEFORE, OLDER, NEWER])

    def test_redeploying_the_running_build_is_allowed(self):
        store = fresh_store()
        safe_deploy(store, NEWER)
        self.assertEqual(safe_deploy(store, NEWER), RESULT_DEPLOYED)

    def test_explicit_rollback_can_go_back_to_an_older_build(self):
        store = fresh_store()
        safe_deploy(store, NEWER)
        self.assertEqual(safe_deploy(store, OLDER, allow_rollback=True), RESULT_DEPLOYED)
        self.assertEqual(store.current, OLDER)


class FixConcurrentDeploys(unittest.TestCase):
    def test_write_after_someone_else_changed_production_is_a_conflict(self):
        store = fresh_store()
        # Both deploy steps read production while it still runs build 40.
        older_plan = plan_deploy(store, OLDER)
        newer_plan = plan_deploy(store, NEWER)
        self.assertEqual(apply_plan(store, newer_plan), RESULT_DEPLOYED)
        self.assertEqual(apply_plan(store, older_plan), RESULT_CONFLICT)
        self.assertEqual(store.current, NEWER)

    def test_naive_write_in_the_same_interleaving_loses_the_newer_build(self):
        store = fresh_store()
        naive_deploy(store, NEWER)
        naive_deploy(store, OLDER)
        self.assertEqual(store.current, OLDER)

    def test_retry_after_conflict_rechecks_and_skips_the_stale_build(self):
        store = fresh_store()
        safe_deploy(store, NEWER)
        self.assertEqual(safe_deploy(store, OLDER), RESULT_SKIPPED_STALE)

    def test_store_revision_increases_on_every_write(self):
        store = fresh_store()
        safe_deploy(store, OLDER)
        safe_deploy(store, NEWER)
        self.assertEqual(store.read(), (NEWER, 2))


if __name__ == "__main__":
    unittest.main()
