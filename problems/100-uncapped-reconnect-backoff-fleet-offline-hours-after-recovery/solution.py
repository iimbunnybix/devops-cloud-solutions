"""Capped, resetting reconnect backoff for long-lived agents.

Monitoring agents reconnect to the control plane with exponential backoff.
The original backoff doubled the wait after every failure with no upper
limit and never reset it, so after a 2-hour outage agents were sleeping for
hours between attempts and stayed offline long after the control plane came
back. The fix caps the wait (MAX_DELAY_S), keeps full jitter so the fleet
does not reconnect in lock-step, and resets to the base delay after a
successful connection.
"""
from __future__ import annotations

import random
import statistics

BASE_DELAY_S = 1.0
BACKOFF_FACTOR = 2.0
# Longest an agent may sleep between attempts once it is in backoff.
MAX_DELAY_S = 60.0


class UncappedBackoff:
    """Original: doubles forever and never resets (jitter alone kept)."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.failures = 0

    def next_delay(self) -> float:
        """Wait before the next attempt; grows without limit."""
        ceiling = BASE_DELAY_S * BACKOFF_FACTOR ** self.failures
        self.failures += 1
        return self.rng.uniform(0, ceiling)

    def on_success(self) -> None:
        """Original bug: the failure count is kept after reconnecting."""


class CappedBackoff:
    """Fix: full jitter under a capped ceiling, reset after success."""

    def __init__(self, rng: random.Random, max_delay: float = MAX_DELAY_S) -> None:
        if max_delay < BASE_DELAY_S:
            raise ValueError("max_delay must be at least the base delay")
        self.rng = rng
        self.max_delay = max_delay
        self.failures = 0

    def next_delay(self) -> float:
        """Random wait in [0, ceiling], where the ceiling stops at max_delay."""
        ceiling = self.current_ceiling()
        # Only count failures while still growing; this also stops the
        # exponent from growing until float overflow on very long outages.
        if ceiling < self.max_delay:
            self.failures += 1
        return self.rng.uniform(0, ceiling)

    def current_ceiling(self) -> float:
        """Upper bound of the next wait."""
        uncapped = BASE_DELAY_S * BACKOFF_FACTOR ** self.failures
        return min(uncapped, self.max_delay)

    def on_success(self) -> None:
        """A working connection means the next outage starts fresh."""
        self.failures = 0


def reconnect_time(backoff: UncappedBackoff | CappedBackoff,
                   disconnected_at: float, control_plane_up_at: float) -> float:
    """Simulated time at which one agent reconnects.

    The agent tries immediately, then sleeps ``next_delay()`` after each
    failure. An attempt succeeds once the control plane is back up.
    """
    now = disconnected_at
    while now < control_plane_up_at:
        now += backoff.next_delay()
    backoff.on_success()
    return now


def fleet_seconds_offline_after_recovery(make_backoff, agent_count: int,
                                         outage_seconds: float, seed: int) -> list[float]:
    """For each agent, how long it stays offline AFTER the outage ends."""
    rng = random.Random(seed)
    extra_offline = []
    for _agent in range(agent_count):
        backoff = make_backoff(rng)
        connected_at = reconnect_time(backoff, 0.0, outage_seconds)
        extra_offline.append(connected_at - outage_seconds)
    return extra_offline


def summarize(extra_offline: list[float]) -> dict[str, float]:
    """Median and worst extra offline time, in seconds."""
    return {"median": statistics.median(extra_offline), "max": max(extra_offline)}
