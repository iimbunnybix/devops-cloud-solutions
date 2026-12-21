"""A 40-second database restart kept a service down until someone started it by hand.

The process supervisor restarts a crashed service after 0.1 seconds, but gives
up for good when the service has started 5 times within 10 seconds. While the
database was restarting, the service crashed on every start and used up its 5
starts in about a second. This module simulates the supervisor, computes a
restart delay that can never reach the limit, and pages when a service has
been down too long.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RestartPolicy:
    """Supervisor settings; the systemd option names are in the comments."""

    restart_delay_ms: int      # RestartSec
    max_starts: int            # StartLimitBurst
    limit_window_ms: int       # StartLimitIntervalSec


@dataclass(frozen=True)
class Outcome:
    """What happened to the service. Times are milliseconds since the first crash."""

    start_attempts: int
    recovered_at_ms: int | None
    gave_up_at_ms: int | None
    paged_at_ms: int | None


# systemd's defaults when a unit file only says "Restart=always".
SYSTEMD_DEFAULT_POLICY = RestartPolicy(restart_delay_ms=100, max_starts=5, limit_window_ms=10_000)
# How long the service runs before it notices that the database is missing.
CRASH_AFTER_MS = 100
PAGE_AFTER_DOWN_MS = 120_000


def limit_reached(start_times_ms: list[int], now_ms: int, policy: RestartPolicy) -> bool:
    """True if one more start now would exceed the allowed starts per window."""
    recent_starts = 0
    for start_time in start_times_ms:
        if now_ms - start_time < policy.limit_window_ms:
            recent_starts += 1
    return recent_starts >= policy.max_starts


def simulate_outage(policy: RestartPolicy, database_back_at_ms: int, stop_at_ms: int) -> Outcome:
    """Run the supervisor until the service is up, given up on, or time runs out."""
    start_times: list[int] = []
    now = 0
    recovered_at = None
    gave_up_at = None
    while now < stop_at_ms:
        if limit_reached(start_times, now, policy):
            gave_up_at = now
            break
        start_times.append(now)
        if now >= database_back_at_ms:
            recovered_at = now
            break
        now += CRASH_AFTER_MS + policy.restart_delay_ms
    paged_at = page_time(recovered_at, stop_at_ms)
    return Outcome(len(start_times), recovered_at, gave_up_at, paged_at)


def page_time(recovered_at_ms: int | None, stop_at_ms: int) -> int | None:
    """Page once the service has been down too long, whatever the supervisor does."""
    down_until = stop_at_ms if recovered_at_ms is None else recovered_at_ms
    if down_until > PAGE_AFTER_DOWN_MS:
        return PAGE_AFTER_DOWN_MS
    return None


def naive_policy() -> RestartPolicy:
    """Original: "Restart=always" and nothing else, so the defaults apply."""
    return SYSTEMD_DEFAULT_POLICY


def patient_policy(max_starts: int = SYSTEMD_DEFAULT_POLICY.max_starts,
                   limit_window_ms: int = SYSTEMD_DEFAULT_POLICY.limit_window_ms) -> RestartPolicy:
    """Fixed: wait long enough between starts that the limit is never reached.

    With one start every window / max_starts milliseconds, at most max_starts
    of them fall inside any window. The crash itself takes extra time on top,
    so the real spacing is a little larger than needed.
    """
    # Round up, because a delay that is slightly too short would hit the limit.
    restart_delay_ms = -(-limit_window_ms // max_starts)
    return RestartPolicy(restart_delay_ms, max_starts, limit_window_ms)


def can_give_up(policy: RestartPolicy) -> bool:
    """CI check: can a service that crashes at once ever reach the start limit?"""
    # The start after max_starts others comes this long after the first one.
    time_of_refused_start = policy.max_starts * policy.restart_delay_ms
    return time_of_refused_start < policy.limit_window_ms
