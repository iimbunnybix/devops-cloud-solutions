"""The dashboard showed 40 free CPUs, but a 4-CPU pod could not be placed.

The capacity check added up the free CPU of all nodes. A pod must fit on one
node, and here every node had only 2 CPUs left, so the free capacity existed
only in pieces that were too small. This version counts how many pods of a
given size fit node by node, looks at CPU and memory together, and reports how
much of the free CPU cannot be used for that pod size.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PodSize:
    """Resources one pod requests (1000 millicores = 1 CPU)."""

    cpu_millicores: int
    memory_mib: int

    def __post_init__(self) -> None:
        """Refuse empty requests: an unlimited number of them would "fit"."""
        if self.cpu_millicores <= 0 or self.memory_mib <= 0:
            raise ValueError("a pod must request some CPU and some memory")


@dataclass(frozen=True)
class Node:
    """What is still unrequested on one node."""

    name: str
    free_cpu_millicores: int
    free_memory_mib: int


@dataclass(frozen=True)
class CapacityReport:
    """Answer to "can this rollout be scheduled?"."""

    wanted_pods: int
    pods_that_fit: int
    free_cpu_millicores: int
    unusable_cpu_millicores: int

    @property
    def is_enough(self) -> bool:
        return self.pods_that_fit >= self.wanted_pods


def total_free_cpu(nodes: list[Node]) -> int:
    """Sum of free CPU over all nodes: what the dashboard showed."""
    return sum(node.free_cpu_millicores for node in nodes)


def naive_has_capacity(nodes: list[Node], pod: PodSize, wanted_pods: int) -> bool:
    """Original: compare the cluster-wide free totals with the total request."""
    total_free_memory = sum(node.free_memory_mib for node in nodes)
    enough_cpu = total_free_cpu(nodes) >= pod.cpu_millicores * wanted_pods
    enough_memory = total_free_memory >= pod.memory_mib * wanted_pods
    return enough_cpu and enough_memory


def pods_fitting_on_node(node: Node, pod: PodSize) -> int:
    """How many pods of this size one node can still take."""
    fit_by_cpu = node.free_cpu_millicores // pod.cpu_millicores
    fit_by_memory = node.free_memory_mib // pod.memory_mib
    # Both resources are needed at once, so the scarcer one decides. An
    # overcommitted node has negative free resources and takes no pod.
    return max(0, min(fit_by_cpu, fit_by_memory))


def check_capacity(nodes: list[Node], pod: PodSize, wanted_pods: int) -> CapacityReport:
    """Fixed: count per node, because a pod cannot be split over nodes."""
    pods_that_fit = 0
    for node in nodes:
        pods_that_fit += pods_fitting_on_node(node, pod)
    free_cpu = total_free_cpu(nodes)
    usable_cpu = pods_that_fit * pod.cpu_millicores
    return CapacityReport(wanted_pods, pods_that_fit, free_cpu, free_cpu - usable_cpu)


def extra_nodes_needed(report: CapacityReport, empty_node: Node, pod: PodSize) -> int:
    """How many new nodes of this kind the rollout needs."""
    missing_pods = max(0, report.wanted_pods - report.pods_that_fit)
    pods_per_new_node = pods_fitting_on_node(empty_node, pod)
    if missing_pods > 0 and pods_per_new_node == 0:
        # Adding nodes forever would never help; a larger node type is needed.
        raise ValueError(f"the pod does not fit on an empty {empty_node.name} node")
    if missing_pods == 0:
        return 0
    # Round up: half a node is not available.
    return -(-missing_pods // pods_per_new_node)
