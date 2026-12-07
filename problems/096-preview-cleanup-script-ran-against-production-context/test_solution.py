import unittest
from datetime import datetime, timedelta

from solution import (EXPECTED_IDENTITIES, CleanupRefused, CleanupRequest, FakeCluster,
                      FakeKubeConfig, Namespace, guarded_cleanup, naive_cleanup,
                      required_confirmation)

NOW = datetime(2026, 3, 10, 2, 0)
PRODUCTION_SERVICES = ["auth", "cart", "catalog", "checkout", "ingress", "inventory",
                       "monitoring", "notifications", "orders", "payments", "search",
                       "recommendations"]


def days_ago(days: int) -> datetime:
    return NOW - timedelta(days=days)


def make_cluster(environment: str, ages_in_days: dict[str, int]) -> FakeCluster:
    """A cluster with the registered identity for ``environment`` and the given namespaces."""
    cluster = FakeCluster(EXPECTED_IDENTITIES[environment])
    for name in ["default", "kube-system"]:
        cluster.namespaces[name] = Namespace(name, days_ago(400))
    for name, age in ages_in_days.items():
        cluster.namespaces[name] = Namespace(name, days_ago(age))
    return cluster


def make_kubeconfig() -> FakeKubeConfig:
    """Preview has 4 stale and 2 fresh PR namespaces; production has 12 old services."""
    preview = make_cluster("preview", {"pr-101": 30, "pr-102": 12, "pr-103": 9, "pr-104": 8,
                                       "pr-105": 2, "pr-106": 0})
    production_ages = {name: 200 for name in PRODUCTION_SERVICES}
    production_ages["flag-rollout"] = 3
    production = make_cluster("production", production_ages)
    staging = make_cluster("staging", {"pr-201": 20, "pr-202": 1})
    contexts = {"preview": preview, "production": production, "staging": staging}
    return FakeKubeConfig(contexts, current_context="preview")


def real_run(environment: str, confirmation: str | None = None,
             max_deletions: int = 10) -> CleanupRequest:
    return CleanupRequest(environment, dry_run=False, confirmation=confirmation,
                          max_deletions=max_deletions)


class ReproduceWrongContextCleanup(unittest.TestCase):
    def test_naive_cleanup_works_as_intended_in_the_preview_context(self):
        kubeconfig = make_kubeconfig()
        self.assertEqual(naive_cleanup(kubeconfig, NOW), ["pr-101", "pr-102", "pr-103", "pr-104"])

    def test_naive_cleanup_after_a_context_switch_deletes_production_services(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.use_context("production")   # earlier debug session
        deleted = naive_cleanup(kubeconfig, NOW)
        self.assertEqual(len(deleted), 12)
        self.assertIn("payments", deleted)
        self.assertNotIn("payments", kubeconfig.contexts["production"].namespaces)


class FixGuardedCleanup(unittest.TestCase):
    def test_empty_target_environment_is_refused(self):
        with self.assertRaises(CleanupRefused):
            CleanupRequest("")

    def test_request_without_target_cannot_be_built(self):
        with self.assertRaises(TypeError):
            CleanupRequest()   # type: ignore[call-arg]

    def test_preview_target_while_connected_to_production_is_refused(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.use_context("production")
        with self.assertRaises(CleanupRefused):
            guarded_cleanup(kubeconfig, real_run("preview"), NOW)
        self.assertEqual(len(kubeconfig.contexts["production"].namespaces), 15)

    def test_context_named_preview_that_points_at_production_is_refused(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.contexts["preview"] = kubeconfig.contexts["production"]
        with self.assertRaises(CleanupRefused):
            guarded_cleanup(kubeconfig, real_run("preview"), NOW)

    def test_default_run_is_a_dry_run_that_deletes_nothing(self):
        kubeconfig = make_kubeconfig()
        report = guarded_cleanup(kubeconfig, CleanupRequest("preview"), NOW)
        self.assertEqual(report.planned, ["pr-101", "pr-102", "pr-103", "pr-104"])
        self.assertEqual(report.deleted, [])
        self.assertEqual(len(kubeconfig.current_cluster().namespaces), 8)

    def test_real_run_on_preview_deletes_only_stale_pr_namespaces(self):
        kubeconfig = make_kubeconfig()
        guarded_cleanup(kubeconfig, real_run("preview"), NOW)
        remaining = sorted(kubeconfig.current_cluster().namespaces)
        self.assertEqual(remaining, ["default", "kube-system", "pr-105", "pr-106"])

    def test_protected_environment_without_confirmation_is_refused(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.use_context("staging")
        with self.assertRaises(CleanupRefused):
            guarded_cleanup(kubeconfig, real_run("staging"), NOW)
        self.assertIn("pr-201", kubeconfig.current_cluster().namespaces)

    def test_protected_environment_with_wrong_confirmation_is_refused(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.use_context("staging")
        with self.assertRaises(CleanupRefused):
            guarded_cleanup(kubeconfig, real_run("staging", confirmation="yes"), NOW)

    def test_protected_environment_with_typed_confirmation_proceeds(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.use_context("staging")
        typed = required_confirmation(EXPECTED_IDENTITIES["staging"], 1)
        self.assertEqual(typed, "delete 1 namespaces in staging-eu1")
        report = guarded_cleanup(kubeconfig, real_run("staging", confirmation=typed), NOW)
        self.assertEqual(report.deleted, ["pr-201"])

    def test_more_deletions_than_the_cap_refuses_the_whole_run(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.use_context("production")
        typed = required_confirmation(EXPECTED_IDENTITIES["production"], 12)
        with self.assertRaises(CleanupRefused):
            guarded_cleanup(kubeconfig, real_run("production", confirmation=typed), NOW)
        self.assertEqual(len(kubeconfig.current_cluster().namespaces), 15)


class EdgeCases(unittest.TestCase):
    def test_unknown_environment_is_refused(self):
        with self.assertRaises(CleanupRefused):
            guarded_cleanup(make_kubeconfig(), real_run("prod"), NOW)

    def test_deletions_exactly_at_the_cap_are_allowed(self):
        kubeconfig = make_kubeconfig()
        report = guarded_cleanup(kubeconfig, real_run("preview", max_deletions=4), NOW)
        self.assertEqual(len(report.deleted), 4)

    def test_one_over_the_cap_is_refused(self):
        with self.assertRaises(CleanupRefused):
            guarded_cleanup(make_kubeconfig(), real_run("preview", max_deletions=3), NOW)

    def test_dry_run_on_production_needs_no_confirmation_and_deletes_nothing(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.use_context("production")
        report = guarded_cleanup(kubeconfig, CleanupRequest("production"), NOW)
        self.assertEqual(len(report.planned), 12)
        self.assertEqual(len(kubeconfig.current_cluster().namespaces), 15)

    def test_system_namespaces_are_never_planned(self):
        report = guarded_cleanup(make_kubeconfig(), CleanupRequest("preview"), NOW)
        self.assertNotIn("kube-system", report.planned)

    def test_confirmation_for_another_count_is_refused(self):
        kubeconfig = make_kubeconfig()
        kubeconfig.use_context("staging")
        stale_text = required_confirmation(EXPECTED_IDENTITIES["staging"], 5)
        with self.assertRaises(CleanupRefused):
            guarded_cleanup(kubeconfig, real_run("staging", confirmation=stale_text), NOW)


if __name__ == "__main__":
    unittest.main()
