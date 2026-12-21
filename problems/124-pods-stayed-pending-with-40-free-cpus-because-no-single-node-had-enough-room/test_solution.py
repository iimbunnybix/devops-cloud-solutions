import unittest

from solution import (
    Node,
    PodSize,
    check_capacity,
    extra_nodes_needed,
    naive_has_capacity,
    total_free_cpu,
)

NODE_COUNT = 20
SEARCH_POD = PodSize(cpu_millicores=4_000, memory_mib=8_192)
SMALL_POD = PodSize(cpu_millicores=500, memory_mib=512)
WANTED_PODS = 6
EMPTY_NODE = Node("standard-16", free_cpu_millicores=16_000, free_memory_mib=65_536)


def fragmented_cluster() -> list[Node]:
    """20 nodes with 2 CPUs and 16 GiB left on each."""
    nodes = []
    for number in range(NODE_COUNT):
        nodes.append(Node(f"node-{number}", free_cpu_millicores=2_000, free_memory_mib=16_384))
    return nodes


class ReproduceProblem(unittest.TestCase):
    def test_dashboard_shows_forty_free_cpus(self):
        self.assertEqual(total_free_cpu(fragmented_cluster()), 40_000)

    def test_old_check_approves_a_rollout_that_cannot_start_one_pod(self):
        nodes = fragmented_cluster()
        self.assertTrue(naive_has_capacity(nodes, SEARCH_POD, WANTED_PODS))
        self.assertEqual(check_capacity(nodes, SEARCH_POD, WANTED_PODS).pods_that_fit, 0)


class FixCountsPerNode(unittest.TestCase):
    def test_fragmented_cluster_is_reported_as_too_small(self):
        report = check_capacity(fragmented_cluster(), SEARCH_POD, WANTED_PODS)
        self.assertFalse(report.is_enough)
        self.assertEqual(report.unusable_cpu_millicores, 40_000)

    def test_same_cluster_has_room_for_small_pods(self):
        report = check_capacity(fragmented_cluster(), SMALL_POD, wanted_pods=80)
        self.assertTrue(report.is_enough)
        self.assertEqual(report.unusable_cpu_millicores, 0)

    def test_same_free_cpu_on_fewer_nodes_is_enough(self):
        nodes = [Node("a", 16_000, 65_536), Node("b", 16_000, 65_536), Node("c", 8_000, 65_536)]
        self.assertEqual(total_free_cpu(nodes), total_free_cpu(fragmented_cluster()))
        self.assertEqual(check_capacity(nodes, SEARCH_POD, WANTED_PODS).pods_that_fit, 10)

    def test_cpu_and_memory_must_be_free_on_the_same_node(self):
        nodes = [Node("cpu-left", 8_000, 1_024), Node("memory-left", 500, 32_768)]
        self.assertTrue(naive_has_capacity(nodes, SEARCH_POD, 1))
        self.assertEqual(check_capacity(nodes, SEARCH_POD, 1).pods_that_fit, 0)

    def test_overcommitted_node_does_not_cancel_a_healthy_one(self):
        nodes = [Node("overcommitted", -8_000, 16_384), Node("healthy", 4_000, 8_192)]
        self.assertEqual(check_capacity(nodes, SEARCH_POD, 1).pods_that_fit, 1)

    def test_pod_without_requests_is_refused(self):
        with self.assertRaises(ValueError):
            PodSize(cpu_millicores=0, memory_mib=512)


class FixSaysHowManyNodesToAdd(unittest.TestCase):
    def test_six_missing_pods_need_two_new_nodes(self):
        report = check_capacity(fragmented_cluster(), SEARCH_POD, WANTED_PODS)
        self.assertEqual(extra_nodes_needed(report, EMPTY_NODE, SEARCH_POD), 2)

    def test_no_node_is_added_when_everything_fits(self):
        report = check_capacity([EMPTY_NODE], SEARCH_POD, 4)
        self.assertEqual(extra_nodes_needed(report, EMPTY_NODE, SEARCH_POD), 0)

    def test_pod_larger_than_an_empty_node_is_an_error(self):
        huge_pod = PodSize(cpu_millicores=32_000, memory_mib=8_192)
        report = check_capacity([], huge_pod, 1)
        with self.assertRaises(ValueError):
            extra_nodes_needed(report, EMPTY_NODE, huge_pod)


if __name__ == "__main__":
    unittest.main()
