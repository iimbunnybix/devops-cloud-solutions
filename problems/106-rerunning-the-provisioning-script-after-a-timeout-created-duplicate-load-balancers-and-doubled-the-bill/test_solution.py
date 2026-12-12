import unittest

from solution import (
    CloudTimeout,
    DesiredResource,
    FakeCloud,
    naive_provision,
    ownership_tags,
    reconcile,
    run_until_success,
)

STACK = "shop-prod"
MAX_ATTEMPTS = 5


def desired_stack() -> list[DesiredResource]:
    """Two services, each with a load balancer and a DNS record."""
    return [
        DesiredResource("web-lb", "load_balancer", (("port", "443"),)),
        DesiredResource("web-dns", "dns_record", (("name", "shop.example.com"),)),
        DesiredResource("api-lb", "load_balancer", (("port", "443"),)),
        DesiredResource("api-dns", "dns_record", (("name", "api.example.com"),)),
    ]


class ReproduceProblem(unittest.TestCase):
    def test_timeouts_and_reruns_double_the_load_balancers(self) -> None:
        cloud = FakeCloud(timeouts_left=2)
        attempts = run_until_success(lambda: naive_provision(cloud, desired_stack()), MAX_ATTEMPTS)
        self.assertEqual(attempts, 3)
        self.assertEqual(cloud.count("load_balancer"), 4)
        self.assertEqual(cloud.count("dns_record"), 2)

    def test_a_plain_rerun_duplicates_everything(self) -> None:
        cloud = FakeCloud()
        naive_provision(cloud, desired_stack())
        naive_provision(cloud, desired_stack())
        self.assertEqual(len(cloud.resources), 8)


class FixReconcile(unittest.TestCase):
    def test_timeouts_and_reruns_create_each_resource_once(self) -> None:
        cloud = FakeCloud(timeouts_left=2)
        attempts = run_until_success(lambda: reconcile(cloud, STACK, desired_stack()), MAX_ATTEMPTS)
        self.assertEqual(attempts, 3)
        self.assertEqual(cloud.count("load_balancer"), 2)
        self.assertEqual(cloud.count("dns_record"), 2)
        self.assertEqual(cloud.create_calls, 4)

    def test_second_run_changes_nothing(self) -> None:
        cloud = FakeCloud()
        reconcile(cloud, STACK, desired_stack())
        report = reconcile(cloud, STACK, desired_stack())
        self.assertEqual(report.created, [])
        self.assertEqual(len(report.unchanged), 4)
        self.assertEqual(len(cloud.resources), 4)

    def test_created_resources_carry_ownership_tags(self) -> None:
        cloud = FakeCloud()
        reconcile(cloud, STACK, desired_stack())
        self.assertEqual(len(cloud.find_by_tags(ownership_tags(STACK, "web-lb"))), 1)

    def test_another_stack_gets_its_own_resources(self) -> None:
        cloud = FakeCloud()
        reconcile(cloud, STACK, desired_stack())
        report = reconcile(cloud, "shop-staging", desired_stack())
        self.assertEqual(len(report.created), 4)
        self.assertEqual(len(cloud.resources), 8)

    def test_changed_settings_are_reported_as_drift_not_recreated(self) -> None:
        cloud = FakeCloud()
        reconcile(cloud, STACK, desired_stack())
        changed = desired_stack()
        changed[0] = DesiredResource("web-lb", "load_balancer", (("port", "8443"),))
        report = reconcile(cloud, STACK, changed)
        self.assertEqual(report.drifted, ["web-lb"])
        self.assertEqual(report.created, [])
        self.assertEqual(cloud.count("load_balancer"), 2)

    def test_existing_duplicates_are_reported_and_left_alone(self) -> None:
        cloud = FakeCloud()
        tags = ownership_tags(STACK, "web-lb")
        cloud.create("load_balancer", (("port", "443"),), tags)
        cloud.create("load_balancer", (("port", "443"),), tags)
        report = reconcile(cloud, STACK, desired_stack())
        self.assertEqual(report.duplicated, ["web-lb"])
        self.assertEqual(cloud.count("load_balancer"), 3)

    def test_untagged_resources_are_not_adopted(self) -> None:
        cloud = FakeCloud()
        naive_provision(cloud, desired_stack())
        report = reconcile(cloud, STACK, desired_stack())
        self.assertEqual(len(report.created), 4)

    def test_operator_gives_up_after_max_attempts(self) -> None:
        cloud = FakeCloud(timeouts_left=10)
        with self.assertRaises(RuntimeError):
            run_until_success(lambda: reconcile(cloud, STACK, desired_stack()), 2)

    def test_timeout_happens_after_the_resource_exists(self) -> None:
        cloud = FakeCloud(timeouts_left=1)
        with self.assertRaises(CloudTimeout):
            reconcile(cloud, STACK, desired_stack())
        self.assertEqual(len(cloud.resources), 1)


if __name__ == "__main__":
    unittest.main()
