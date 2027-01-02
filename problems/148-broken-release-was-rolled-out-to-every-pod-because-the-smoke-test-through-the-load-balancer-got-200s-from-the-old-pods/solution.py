"""Post-deploy smoke test that proves the *new* version answers correctly.

After the first batch of a rolling deploy, the pipeline sent a few requests
through the load balancer and passed if they all returned HTTP 200. Most
pods still ran the old release, so the requests were usually answered by
old pods; the broken new release was marked good and rolled out everywhere.

The fix reads the ``X-App-Version`` header of every response and only counts
answers from the commit being deployed: it needs N consecutive 200s from the
new version, fails on the first error from it, and fails if the new version
never answers within the probe budget. ``probe_new_instances`` does the same
by calling each new pod directly instead of going through the load balancer.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable

VERSION_HEADER = "X-App-Version"
SMOKE_PATH = "/api/cart"
HTTP_OK = 200
HTTP_SERVER_ERROR = 500
HTTP_UNAVAILABLE = 503
NAIVE_SMOKE_REQUESTS = 5          # what the original pipeline sent
REQUIRED_NEW_VERSION_SUCCESSES = 5
MAX_SMOKE_PROBES = 300            # budget before "new version never answered"
DIRECT_PROBES_PER_INSTANCE = 3


@dataclass
class Response:
    status: int
    headers: dict[str, str]


@dataclass
class Pod:
    """One instance: its version, whether that build is broken, and readiness."""
    name: str
    version: str
    broken: bool = False
    ready: bool = True

    def handle(self, path: str) -> Response:
        """Every build reports its version; a broken build fails real requests."""
        status = HTTP_SERVER_ERROR if self.broken else HTTP_OK
        return Response(status, {VERSION_HEADER: self.version})


class FakeLoadBalancer:
    """Sends each request to a random ready pod; seeded so tests are repeatable."""

    def __init__(self, pods: list[Pod], seed: int) -> None:
        self.pods = pods
        self.rng = random.Random(seed)

    def get(self, path: str) -> Response:
        ready = [pod for pod in self.pods if pod.ready]
        if not ready:
            return Response(HTTP_UNAVAILABLE, {})
        return self.rng.choice(ready).handle(path)


@dataclass(frozen=True)
class SmokeResult:
    passed: bool
    reason: str
    probes: int


SmokeTest = Callable[[FakeLoadBalancer, str], SmokeResult]


# --- the original, buggy smoke test ---------------------------------------------
def naive_smoke_test(lb: FakeLoadBalancer, commit: str) -> SmokeResult:
    """Original check: a handful of requests, pass if all are 200 (commit unused)."""
    for probe in range(1, NAIVE_SMOKE_REQUESTS + 1):
        if lb.get(SMOKE_PATH).status != HTTP_OK:
            return SmokeResult(False, "non-200 response", probe)
    return SmokeResult(True, "all responses 200", NAIVE_SMOKE_REQUESTS)


# --- the fix: version-aware smoke tests -----------------------------------------
def verified_smoke_test(lb: FakeLoadBalancer, commit: str) -> SmokeResult:
    """Pass only after N consecutive 200s served by the commit being deployed."""
    streak = 0
    for probe in range(1, MAX_SMOKE_PROBES + 1):
        response = lb.get(SMOKE_PATH)
        # Answers from old pods say nothing about the new release: skip them.
        if response.headers.get(VERSION_HEADER) != commit:
            continue
        if response.status != HTTP_OK:
            return SmokeResult(False, f"new version {commit} returned {response.status}", probe)
        streak += 1
        if streak == REQUIRED_NEW_VERSION_SUCCESSES:
            return SmokeResult(True, f"{streak} consecutive 200s from {commit}", probe)
    return SmokeResult(False, f"new version {commit} answered {streak} of "
                              f"{REQUIRED_NEW_VERSION_SUCCESSES} times in {MAX_SMOKE_PROBES} probes",
                       MAX_SMOKE_PROBES)


def probe_new_instances(pods: list[Pod], commit: str) -> SmokeResult:
    """Call every pod of the new commit directly; each must answer 200 with it."""
    new_pods = [pod for pod in pods if pod.version == commit]
    if not new_pods:
        return SmokeResult(False, f"no instance runs {commit}", 0)
    probes = 0
    for pod in new_pods:
        # A pod that is not ready is not serving; it does not count as a pass.
        if not pod.ready:
            return SmokeResult(False, f"{pod.name} is not ready", probes)
        for _ in range(DIRECT_PROBES_PER_INSTANCE):
            probes += 1
            response = pod.handle(SMOKE_PATH)
            if response.status != HTTP_OK or response.headers.get(VERSION_HEADER) != commit:
                return SmokeResult(False, f"{pod.name} returned {response.status}", probes)
    return SmokeResult(True, f"{len(new_pods)} new instances answered", probes)


# --- a tiny rolling deploy that uses a smoke test as its gate -------------------
def make_fleet(size: int, version: str) -> list[Pod]:
    """A fleet of healthy pods all running one version."""
    return [Pod(f"pod-{number}", version) for number in range(size)]


def replace_pods(pods: list[Pod], count: int, commit: str, broken: bool, ready: bool) -> None:
    """Replace the first ``count`` old pods with pods running ``commit``."""
    replaced = 0
    for index, pod in enumerate(pods):
        if replaced == count:
            return
        if pod.version != commit:
            pods[index] = Pod(pod.name, commit, broken, ready)
            replaced += 1


@dataclass(frozen=True)
class DeployOutcome:
    completed: bool
    new_pods: int
    smoke: SmokeResult


def rolling_deploy(pods: list[Pod], commit: str, first_batch: int, smoke_test: SmokeTest, seed: int,
                   broken: bool = False, ready: bool = True) -> DeployOutcome:
    """Deploy one batch, run the smoke test through the LB, then finish or stop."""
    replace_pods(pods, first_batch, commit, broken, ready)
    smoke = smoke_test(FakeLoadBalancer(pods, seed), commit)
    if smoke.passed:
        replace_pods(pods, len(pods), commit, broken, ready)
    new_pods = sum(1 for pod in pods if pod.version == commit)
    return DeployOutcome(smoke.passed, new_pods, smoke)
