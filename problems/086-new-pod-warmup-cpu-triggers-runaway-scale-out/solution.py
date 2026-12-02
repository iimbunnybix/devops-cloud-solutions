"""Stop warm-up CPU of brand-new pods from triggering more scale-ups.

A JVM service burns a full CPU core for its first few minutes (JIT
compilation, cache loading) before it takes any traffic. The autoscaler
averaged CPU over ALL pods, so every scale-up added pods at 100% CPU, the
average went UP, and the autoscaler added even more pods until it hit the
maximum, then scaled back down once they warmed up, over and over.

The fix ignores pods that are still inside their initialization period
(the same idea as Kubernetes' --horizontal-pod-autoscaler-cpu-initialization-period)
and sizes the fleet only from pods that are actually serving traffic.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

TARGET_CPU = 0.60
REQUESTS_PER_POD_PER_MINUTE_AT_FULL_CPU = 1_000
# A new pod spends this long warming up: full CPU, no traffic.
WARMUP_MINUTES = 3
WARMUP_CPU = 1.0
# Ignore CPU samples from pods younger than this (at least the warm-up time).
INITIALIZATION_PERIOD_MINUTES = WARMUP_MINUTES


@dataclass(frozen=True)
class Limits:
    """Bounds on the fleet size."""
    min_pods: int = 2
    max_pods: int = 50

    def clamp(self, pods: int) -> int:
        """Keep a desired pod count inside [min_pods, max_pods]."""
        return max(self.min_pods, min(self.max_pods, pods))


@dataclass(frozen=True)
class PodSample:
    """One pod's CPU (fraction of its request) and age at the end of a minute."""
    age_minutes: int
    cpu: float


def is_serving(age_minutes: int) -> bool:
    """A pod takes traffic only after it has finished warming up."""
    return age_minutes >= WARMUP_MINUTES


def pod_cpu_samples(pod_ages: list[int], requests_per_minute: int) -> list[PodSample]:
    """Measure every pod for one minute: warming pods burn CPU, the rest share traffic."""
    serving = 0
    for age in pod_ages:
        if is_serving(age):
            serving += 1
    serving_cpu = 0.0
    if serving > 0:
        load = requests_per_minute / (serving * REQUESTS_PER_POD_PER_MINUTE_AT_FULL_CPU)
        serving_cpu = min(1.0, load)
    samples = []
    for age in pod_ages:
        cpu = serving_cpu if is_serving(age) else WARMUP_CPU
        samples.append(PodSample(age, cpu))
    return samples


def naive_desired_pods(samples: list[PodSample], limits: Limits) -> int:
    """Original scaler: desired = pods * average CPU of ALL pods / target."""
    average = sum(sample.cpu for sample in samples) / len(samples)
    return limits.clamp(math.ceil(len(samples) * average / TARGET_CPU))


def initialized_samples(samples: list[PodSample]) -> list[PodSample]:
    """Pods old enough that their CPU reflects real traffic."""
    mature = []
    for sample in samples:
        if sample.age_minutes >= INITIALIZATION_PERIOD_MINUTES:
            mature.append(sample)
    return mature


def fixed_desired_pods(samples: list[PodSample], limits: Limits) -> int:
    """Fixed scaler: size the fleet from initialized pods only.

    While new pods warm up, the decision rests on the pods that serve the
    load. If no pod is initialized yet, keep the current size: there is no
    trustworthy signal to act on.
    """
    mature = initialized_samples(samples)
    if not mature:
        return limits.clamp(len(samples))
    total_cpu = sum(sample.cpu for sample in mature)
    desired = math.ceil(total_cpu / TARGET_CPU)
    # Never scale below pods that are still starting: they were added for a reason.
    return limits.clamp(max(desired, len(samples) - len(mature)))


Scaler = Callable[[list[PodSample], Limits], int]


@dataclass
class History:
    """Pod count used in each simulated minute."""
    pods: list[int] = field(default_factory=list)

    def peak(self) -> int:
        return max(self.pods)


def resize(pod_ages: list[int], desired: int) -> list[int]:
    """Add new pods (age 0) or remove the youngest ones first."""
    ages = sorted(pod_ages, reverse=True)
    if desired < len(ages):
        return ages[:desired]
    return ages + [0] * (desired - len(ages))


def simulate(traffic_per_minute: list[int], scaler: Scaler, limits: Limits,
             start_pods: int) -> History:
    """Run the fleet minute by minute; the scaler's decision applies next minute.

    Starting pods are already warm (they have been running for a while).
    """
    history = History()
    pod_ages = [WARMUP_MINUTES] * start_pods
    for requests in traffic_per_minute:
        history.pods.append(len(pod_ages))
        samples = pod_cpu_samples(pod_ages, requests)
        desired = scaler(samples, limits)
        pod_ages = [age + 1 for age in pod_ages]
        pod_ages = resize(pod_ages, desired)
    return history
