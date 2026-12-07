"""Page when the autoscaler is pinned at its replica ceiling while demand keeps rising.

During a traffic surge the HPA reached its max replica count and stayed there
for hours. The only alert watched the per-pod CPU average, which plateaued
around 85% (each pod's worker pool was full, so extra requests queued instead
of burning CPU) and never crossed the 90% threshold. Nobody was paged while
the queue and latency grew.

``SaturationAlert`` watches the HPA itself: it fires when the deployment is at
max replicas AND utilisation is above the HPA target (the HPA wants more pods
than it may create), sustained for 15 minutes so brief touches of max do not
page. It uses an injected clock so the timing is testable.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

# The old alert: page when the average CPU across pods reaches 90%.
NAIVE_CPU_PAGE_THRESHOLD = 0.90
# Kubernetes' HPA ignores ratios within 10% of the target; we use the same
# tolerance so we only call it "demand" when the HPA itself would scale out.
HPA_TOLERANCE = 0.10
# Saturation must last this long before paging; shorter peaks are absorbed
# by the headroom between the target and full utilisation.
DEFAULT_SUSTAIN_SECONDS = 15 * 60
# If no sample arrives for this long, we no longer know the state was
# continuous, so the sustain timer starts again.
MAX_SAMPLE_GAP_SECONDS = 5 * 60

FIRING = "FIRING"
RESOLVED = "RESOLVED"


class Clock(Protocol):
    """Anything that can tell the current time in seconds."""

    def now(self) -> float: ...


class FakeClock:
    """A clock the tests move forward by hand."""

    def __init__(self, start: float = 0.0) -> None:
        self.current = start

    def now(self) -> float:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += seconds


@dataclass(frozen=True)
class HpaSnapshot:
    """One reading of an HPA: replica counts and average CPU vs. its target."""

    current_replicas: int
    max_replicas: int
    cpu_utilisation: float      # average across pods, 0.85 means 85%
    target_utilisation: float   # the HPA's target, e.g. 0.60

    def __post_init__(self) -> None:
        if self.target_utilisation <= 0:
            raise ValueError("target_utilisation must be positive")
        if self.max_replicas < 1:
            raise ValueError("max_replicas must be at least 1")


def naive_cpu_alert(snapshot: HpaSnapshot) -> bool:
    """The original alert: page only if the per-pod CPU average reaches 90%."""
    return snapshot.cpu_utilisation >= NAIVE_CPU_PAGE_THRESHOLD


def uncapped_desired_replicas(snapshot: HpaSnapshot) -> int:
    """Replicas the HPA would ask for if there were no max (its scaling formula)."""
    ratio = snapshot.cpu_utilisation / snapshot.target_utilisation
    return math.ceil(snapshot.current_replicas * ratio)


def has_demand_above_target(snapshot: HpaSnapshot) -> bool:
    """True when utilisation is far enough above target that the HPA wants more pods."""
    limit = snapshot.target_utilisation * (1 + HPA_TOLERANCE)
    return snapshot.cpu_utilisation > limit


def is_saturated(snapshot: HpaSnapshot) -> bool:
    """At the replica ceiling AND still wanting more pods.

    Being at max alone is fine (a correctly sized peak); high CPU alone is
    fine (the HPA will add pods). Only both together mean nobody is coming
    to help.
    """
    at_max = snapshot.current_replicas >= snapshot.max_replicas
    wants_more = uncapped_desired_replicas(snapshot) > snapshot.max_replicas
    return at_max and wants_more and has_demand_above_target(snapshot)


class SaturationAlert:
    """Fires once when saturation lasts ``sustain_seconds``; resolves when it ends."""

    def __init__(self, clock: Clock,
                 sustain_seconds: float = DEFAULT_SUSTAIN_SECONDS) -> None:
        self.clock = clock
        self.sustain_seconds = sustain_seconds
        self.saturated_since: float | None = None
        self.last_sample_at: float | None = None
        self.firing = False

    def observe(self, snapshot: HpaSnapshot) -> str | None:
        """Feed one snapshot. Returns FIRING or RESOLVED on a change, else None."""
        now = self.clock.now()
        self._restart_timer_after_gap(now)
        self.last_sample_at = now
        if not is_saturated(snapshot):
            return self._clear()
        if self.saturated_since is None:
            self.saturated_since = now
        lasted = now - self.saturated_since
        if not self.firing and lasted >= self.sustain_seconds:
            self.firing = True
            return FIRING
        return None

    def _restart_timer_after_gap(self, now: float) -> None:
        """Forget a running timer if samples stopped arriving for too long.

        WHY: two saturated samples 20 minutes apart do not prove the HPA was
        saturated for the 20 minutes in between.
        """
        if self.last_sample_at is None or self.firing:
            return
        if now - self.last_sample_at > MAX_SAMPLE_GAP_SECONDS:
            self.saturated_since = None

    def _clear(self) -> str | None:
        """Reset the timer; report RESOLVED only if we had paged."""
        self.saturated_since = None
        if self.firing:
            self.firing = False
            return RESOLVED
        return None
