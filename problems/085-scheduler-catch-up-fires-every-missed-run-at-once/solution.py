"""Stop a recovering scheduler from firing every missed run at once.

A job scheduler that was down for six hours came back and "caught up" by
starting every 5-minute run it had missed: 72 copies of the usage-sync job
in the same second. Each copy pulled the same data from the partner API and
the database, which rate-limited and stalled everything else.

The fix is an explicit misfire policy. COALESCE replaces all missed runs
with ONE run whose data window covers the whole gap, so no data is skipped.
SKIP_LATE drops runs that are past a start deadline and waits for the next
regular tick, for jobs whose old runs are worthless (e.g. a "refresh the
dashboard" job).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

SECONDS_PER_MINUTE = 60
DEFAULT_INTERVAL_SECONDS = 5 * SECONDS_PER_MINUTE
# A run that starts within this many seconds of its tick still counts as on time.
DEFAULT_START_DEADLINE_SECONDS = 2 * SECONDS_PER_MINUTE


class MisfirePolicy(Enum):
    """What to do with runs whose scheduled time passed while the scheduler was down."""
    COALESCE = "coalesce"
    SKIP_LATE = "skip_late"


@dataclass(frozen=True)
class RunRequest:
    """One job run to start now, and the data window it is responsible for."""
    scheduled_for: int   # the tick this run belongs to (epoch seconds)
    window_start: int    # process data from here (inclusive) ...
    window_end: int      # ... up to here (exclusive)


def validate_interval(interval_seconds: int) -> None:
    """A zero or negative interval would loop forever when listing ticks."""
    if interval_seconds <= 0:
        raise ValueError(f"interval must be positive, got {interval_seconds}")


def missed_ticks(last_tick: int, now: int, interval_seconds: int) -> list[int]:
    """Every tick after ``last_tick`` up to and including ``now``."""
    validate_interval(interval_seconds)
    ticks = []
    tick = last_tick + interval_seconds
    while tick <= now:
        ticks.append(tick)
        tick += interval_seconds
    return ticks


def naive_due_runs(last_tick: int, now: int,
                   interval_seconds: int = DEFAULT_INTERVAL_SECONDS) -> list[RunRequest]:
    """Original scheduler: start one run for EVERY tick that has passed.

    Fine when the scheduler is healthy (one tick passes per check), but after
    an outage it starts all the missed runs together.
    """
    runs = []
    for tick in missed_ticks(last_tick, now, interval_seconds):
        runs.append(RunRequest(tick, tick - interval_seconds, tick))
    return runs


def coalesced_run(last_tick: int, ticks: list[int]) -> list[RunRequest]:
    """Merge all due ticks into one run that covers every missed window."""
    if not ticks:
        return []
    latest = ticks[-1]
    # The window starts where the last completed run stopped, so the single
    # catch-up run processes everything the skipped runs would have.
    return [RunRequest(latest, last_tick, latest)]


def on_time_runs(ticks: list[int], now: int, interval_seconds: int,
                 start_deadline_seconds: int) -> list[RunRequest]:
    """Keep only the newest tick, and only if it is still within its start deadline."""
    if not ticks:
        return []
    latest = ticks[-1]
    if now - latest > start_deadline_seconds:
        return []
    return [RunRequest(latest, latest - interval_seconds, latest)]


def plan_runs(last_tick: int, now: int, policy: MisfirePolicy,
              interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
              start_deadline_seconds: int = DEFAULT_START_DEADLINE_SECONDS) -> list[RunRequest]:
    """Fixed scheduler: decide which runs to start now. Never returns more than one."""
    if now < last_tick:
        # The clock stepped backwards; starting runs now would repeat old ones.
        return []
    ticks = missed_ticks(last_tick, now, interval_seconds)
    if policy is MisfirePolicy.COALESCE:
        return coalesced_run(last_tick, ticks)
    return on_time_runs(ticks, now, interval_seconds, start_deadline_seconds)


def next_last_tick(last_tick: int, now: int,
                   interval_seconds: int = DEFAULT_INTERVAL_SECONDS) -> int:
    """The tick to remember after planning, even if SKIP_LATE dropped it.

    Advancing past skipped ticks is what stops them from being retried on
    every later check.
    """
    ticks = missed_ticks(last_tick, now, interval_seconds)
    if not ticks:
        return last_tick
    return ticks[-1]


def covered_seconds(runs: list[RunRequest]) -> int:
    """Total length of data the runs process (used to prove no gap or overlap)."""
    total = 0
    for run in runs:
        total += run.window_end - run.window_start
    return total
