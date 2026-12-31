"""Make a rolling deploy wait until each new instance stays healthy, not until it first answers.

The deploy script updated servers one at a time and moved on as soon as the
new instance's health check returned OK once. A release with a crash that
happened 20 seconds after startup passed that check on every server, so the
whole fleet ended up in a crash loop: up for 20 seconds, down for 10.

The fixed gate "soaks" every new instance: it must pass every probe for
SOAK_SECONDS and must not restart during that time (a restart counter that
goes up means it crashed between probes). Any failure rolls that instance
back and stops the rollout before the next server is touched.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PROBE_INTERVAL_SECONDS = 2.0
FIRST_HEALTHY_TIMEOUT_SECONDS = 30.0
SOAK_SECONDS = 60.0
RESTART_SECONDS = 10.0  # time the supervisor needs to bring a crashed process back


@dataclass
class FakeClock:
    now: float = 0.0


@dataclass(frozen=True)
class Release:
    version: str
    crash_after_seconds: float | None = None  # None: never crashes


@dataclass
class Instance:
    """A server that restarts its process automatically after a crash."""

    name: str
    release: Release
    deployed_at: float = 0.0
    restart_seconds: float = RESTART_SECONDS

    def _cycle_position(self, now: float) -> tuple[int, float]:
        """(restarts so far, seconds since the current process started)."""
        crash_after = self.release.crash_after_seconds
        elapsed = now - self.deployed_at
        if crash_after is None:
            return 0, elapsed
        cycle = crash_after + self.restart_seconds
        return int(elapsed // cycle), elapsed % cycle

    def is_healthy(self, now: float) -> bool:
        crash_after = self.release.crash_after_seconds
        _, since_start = self._cycle_position(now)
        return crash_after is None or since_start < crash_after

    def restart_count(self, now: float) -> int:
        restarts, _ = self._cycle_position(now)
        return restarts


@dataclass
class RolloutResult:
    status: str  # "completed" or "rolled_back"
    updated: list[str] = field(default_factory=list)
    failed_instance: str | None = None


def deploy(instance: Instance, release: Release, clock: FakeClock) -> None:
    instance.release = release
    instance.deployed_at = clock.now


def wait_for_first_healthy(instance: Instance, clock: FakeClock) -> bool:
    """Original gate: poll until the first OK probe."""
    waited = 0.0
    while waited < FIRST_HEALTHY_TIMEOUT_SECONDS:
        clock.now += PROBE_INTERVAL_SECONDS
        waited += PROBE_INTERVAL_SECONDS
        if instance.is_healthy(clock.now):
            return True
    return False


def soak(instance: Instance, clock: FakeClock) -> bool:
    """Fixed gate: every probe must pass for SOAK_SECONDS with no restarts."""
    restarts_at_start = instance.restart_count(clock.now)
    soaked = 0.0
    while soaked < SOAK_SECONDS:
        clock.now += PROBE_INTERVAL_SECONDS
        soaked += PROBE_INTERVAL_SECONDS
        if not instance.is_healthy(clock.now):
            return False
        # A crash and restart between two probes would otherwise go unseen.
        if instance.restart_count(clock.now) != restarts_at_start:
            return False
    return True


def rolling_deploy(fleet: list[Instance], release: Release, clock: FakeClock,
                   gate=soak) -> RolloutResult:
    """Update one instance at a time; on a failed gate roll it back and stop."""
    result = RolloutResult(status="completed")
    for instance in fleet:
        previous_release = instance.release
        deploy(instance, release, clock)
        if not gate(instance, clock):
            deploy(instance, previous_release, clock)
            result.status = "rolled_back"
            result.failed_instance = instance.name
            return result
        result.updated.append(instance.name)
    return result


def naive_rolling_deploy(fleet: list[Instance], release: Release,
                         clock: FakeClock) -> RolloutResult:
    """Original script: same loop, but the gate is a single OK probe."""
    return rolling_deploy(fleet, release, clock, gate=wait_for_first_healthy)


def healthy_fraction(instance: Instance, start: float, seconds: float) -> float:
    """Share of one-second samples in which the instance was healthy."""
    samples = int(seconds)
    healthy = 0
    for offset in range(samples):
        if instance.is_healthy(start + offset):
            healthy += 1
    return healthy / samples
