"""Canary traffic split by an explicit weight instead of by pod counts.

The team ran canaries by starting one pod of the new version next to the stable
pods behind the same load balancer. The balancer spreads requests evenly over
pods, so the canary's share was canary_pods / all_pods, not the 1% written in
the rollout plan. With three stable pods the "1% canary" took 25% of traffic,
and a bad build broke a quarter of checkouts. This version routes in two steps:
first choose the version by a configured weight (in basis points), then spread
requests evenly over that version's pods. Pod counts no longer change the split.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

BASIS_POINTS_TOTAL = 10_000   # 100% = 10,000 basis points, so 1% = 100
STABLE = "stable"
CANARY = "canary"


@dataclass
class Pod:
    name: str
    version: str


def make_pods(stable_count: int, canary_count: int) -> list[Pod]:
    """Stable pods first, then canary pods."""
    pods = [Pod(f"stable-{index}", STABLE) for index in range(stable_count)]
    pods += [Pod(f"canary-{index}", CANARY) for index in range(canary_count)]
    return pods


class NaiveRoundRobinBalancer:
    """Original setup: one pool with every pod, each pod gets an equal turn."""

    def __init__(self, pods: list[Pod]) -> None:
        self.pods = pods
        self.next_index = 0

    def route(self) -> Pod:
        pod = self.pods[self.next_index % len(self.pods)]
        self.next_index += 1
        return pod


@dataclass
class PodGroup:
    """Round-robin over the pods of one version."""
    pods: list[Pod]
    next_index: int = 0

    def pick(self) -> Pod:
        pod = self.pods[self.next_index % len(self.pods)]
        self.next_index += 1
        return pod


@dataclass
class WeightedCanaryRouter:
    """Fixed setup: pick the version by weight, then a pod within that version."""
    pods: list[Pod]
    canary_weight_basis_points: int
    # Accumulates the canary's share; each full 10,000 earns the canary one request.
    canary_credit: int = 0
    groups: dict[str, PodGroup] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 0 <= self.canary_weight_basis_points <= BASIS_POINTS_TOTAL:
            raise ValueError("canary weight must be between 0 and 10,000 basis points")
        for version in (STABLE, CANARY):
            version_pods = [pod for pod in self.pods if pod.version == version]
            self.groups[version] = PodGroup(version_pods)
        if self.canary_weight_basis_points > 0 and not self.groups[CANARY].pods:
            raise ValueError("canary weight set but there are no canary pods")
        if self.canary_weight_basis_points < BASIS_POINTS_TOTAL and not self.groups[STABLE].pods:
            raise ValueError("stable share set but there are no stable pods")

    def choose_version(self) -> str:
        """Deterministic weighted choice: exactly `weight` out of every 10,000 requests."""
        self.canary_credit += self.canary_weight_basis_points
        if self.canary_credit >= BASIS_POINTS_TOTAL:
            self.canary_credit -= BASIS_POINTS_TOTAL
            return CANARY
        return STABLE

    def route(self) -> Pod:
        return self.groups[self.choose_version()].pick()


def naive_canary_share(stable_count: int, canary_count: int) -> float:
    """Share of traffic the canary gets when the balancer treats all pods alike."""
    return canary_count / (stable_count + canary_count)


def send_requests(balancer, request_count: int) -> Counter:
    """Route `request_count` requests and count them per pod name."""
    per_pod: Counter = Counter()
    for _ in range(request_count):
        per_pod[balancer.route().name] += 1
    return per_pod


def requests_per_version(per_pod: Counter) -> Counter:
    """Collapse per-pod counts into per-version counts using the pod name prefix."""
    per_version: Counter = Counter()
    for pod_name, count in per_pod.items():
        per_version[pod_name.split("-")[0]] += count
    return per_version
