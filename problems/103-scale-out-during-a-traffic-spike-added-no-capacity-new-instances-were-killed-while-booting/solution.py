"""Auto-scaling group that kills instances before they finish booting.

The group started health-checking new instances after a 60 s grace period and
replaced any instance that failed 3 checks in a row. After a release, the
service needed about 150 s to boot (bigger cache warm-up). Every new instance
was declared unhealthy at 80 s and replaced by another one that met the
same fate, so a scale-out during a traffic spike added no capacity at all.

The fix stops judging an instance until it reports ready (a lifecycle hook),
with a generous hard deadline for instances that never become ready, and
breaks replacement loops: if several instances in a row die without ever
becoming healthy, it stops replacing and pages a human, because replacing
will not help.
"""
from __future__ import annotations

from dataclasses import dataclass, field

CHECK_INTERVAL_SECONDS = 10
UNHEALTHY_THRESHOLD = 3
NAIVE_GRACE_SECONDS = 60
BOOT_DEADLINE_SECONDS = 600
LOOP_BREAKER_LIMIT = 3     # instances in a row that never became healthy


@dataclass
class Instance:
    instance_id: int
    launched_at: int
    boot_seconds: int | None          # None = never finishes booting
    failed_checks: int = 0
    ever_healthy: bool = False

    def is_healthy(self, now: int) -> bool:
        if self.boot_seconds is None:
            return False
        return now - self.launched_at >= self.boot_seconds


@dataclass
class GroupState:
    desired: int
    boot_seconds: int | None
    instances: list[Instance] = field(default_factory=list)
    next_id: int = 1
    terminated_before_healthy: int = 0
    never_healthy_streak: int = 0
    replacement_paused: bool = False
    alerts: list[str] = field(default_factory=list)

    def launch(self, now: int) -> None:
        self.instances.append(Instance(self.next_id, now, self.boot_seconds))
        self.next_id += 1

    def terminate(self, instance: Instance) -> None:
        self.instances.remove(instance)
        if not instance.ever_healthy:
            self.terminated_before_healthy += 1
            self.never_healthy_streak += 1

    def healthy_count(self, now: int) -> int:
        return sum(1 for instance in self.instances if instance.is_healthy(now))


def record_check(instance: Instance, now: int) -> None:
    """Update the failure streak from one health check."""
    if instance.is_healthy(now):
        instance.ever_healthy = True
        instance.failed_checks = 0
    else:
        instance.failed_checks += 1


def naive_should_terminate(instance: Instance, now: int) -> bool:
    """Original: judge every instance once a fixed grace period has passed."""
    if now - instance.launched_at < NAIVE_GRACE_SECONDS:
        return False
    record_check(instance, now)
    return instance.failed_checks >= UNHEALTHY_THRESHOLD


def should_terminate(instance: Instance, now: int) -> bool:
    """Fixed: booting instances are judged only by the boot deadline.

    A healthy-then-failing instance is still replaced after 3 failed checks.
    """
    if not instance.ever_healthy:
        record_check(instance, now)
        if instance.ever_healthy:
            return False
        return now - instance.launched_at >= BOOT_DEADLINE_SECONDS
    record_check(instance, now)
    return instance.failed_checks >= UNHEALTHY_THRESHOLD


def run_group(state: GroupState, terminate_rule, duration_seconds: int,
              use_loop_breaker: bool) -> GroupState:
    """Simulate the group's control loop, one health-check interval per step."""
    for now in range(0, duration_seconds + 1, CHECK_INTERVAL_SECONDS):
        for instance in list(state.instances):
            was_healthy_before = instance.ever_healthy
            if terminate_rule(instance, now):
                state.terminate(instance)
                continue
            # One instance booting successfully proves the image works.
            if instance.ever_healthy and not was_healthy_before:
                state.never_healthy_streak = 0
        if use_loop_breaker:
            check_loop_breaker(state)
        if not state.replacement_paused:
            while len(state.instances) < state.desired:
                state.launch(now)
    return state


def check_loop_breaker(state: GroupState) -> None:
    """Pause replacement and alert when instances keep dying while booting."""
    if state.replacement_paused or state.never_healthy_streak < LOOP_BREAKER_LIMIT:
        return
    state.replacement_paused = True
    state.alerts.append(
        f"{state.never_healthy_streak} instances in a row never became healthy; "
        "replacement paused (bad image or config?)")
