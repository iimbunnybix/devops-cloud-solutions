"""Small server pools never received a release: 25% of 3 hosts is 0 hosts.

The in-house deploy tool sizes each rolling batch as ``int(hosts * 25%)``.
For the 40-host web pool that is 10 hosts, but for the 3-host admin pool
it truncates to 0. Every tick then updated zero hosts, so the rollout made
no progress until it hit its timeout, and the pool stayed on the old build.

The fix resolves the percentage to at least one host, rejects nonsense
percentages up front, and switches to "surge" (start the new host before
stopping the old one) when a batch would take the whole pool offline.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_BATCH_PERCENT = 25
MAX_ROLLOUT_TICKS = 50


@dataclass
class RolloutResult:
    completed: bool
    ticks_used: int
    hosts_on_new_build: int
    lowest_serving_hosts: int


def naive_batch_size(pool_size: int, batch_percent: int) -> int:
    """Original: truncating conversion, so small pools get 0."""
    return int(pool_size * batch_percent / 100)


def run_rollout(pool_size: int, batch_size: int, surge: bool = False,
                max_ticks: int = MAX_ROLLOUT_TICKS) -> RolloutResult:
    """Simulate a rolling update, one batch per tick, until done or timed out."""
    updated = 0
    ticks = 0
    lowest_serving = pool_size
    while updated < pool_size and ticks < max_ticks:
        ticks += 1
        batch = min(batch_size, pool_size - updated)
        if surge:
            # WHY: in surge mode new hosts start before old ones stop, so the
            # pool never drops below its normal size.
            serving_during_batch = pool_size
        else:
            serving_during_batch = pool_size - batch
        lowest_serving = min(lowest_serving, serving_during_batch)
        updated += batch
    return RolloutResult(updated == pool_size, ticks, updated, lowest_serving)


def naive_rollout(pool_size: int, batch_percent: int = DEFAULT_BATCH_PERCENT) -> RolloutResult:
    """The original deploy for one pool."""
    return run_rollout(pool_size, naive_batch_size(pool_size, batch_percent))


@dataclass(frozen=True)
class RolloutPlan:
    batch_size: int
    surge: bool


def validate_percent(batch_percent: int) -> None:
    """Reject settings that can never make progress or make no sense."""
    if batch_percent <= 0 or batch_percent > 100:
        raise ValueError(f"batch percent must be in 1..100, got {batch_percent}")


def plan_rollout(pool_size: int, batch_percent: int = DEFAULT_BATCH_PERCENT) -> RolloutPlan:
    """Resolve a percentage into a batch size that always makes progress."""
    validate_percent(batch_percent)
    if pool_size <= 0:
        raise ValueError("pool has no hosts to deploy to")
    # WHY: round down to protect capacity on big pools, but never below one
    # host, otherwise the rollout cannot move at all.
    batch_size = max(1, math.floor(pool_size * batch_percent / 100))
    # WHY: if one batch is the whole pool (e.g. a single host), replacing it
    # in place is a full outage; add the new host first instead.
    surge = batch_size >= pool_size
    return RolloutPlan(batch_size, surge)


def safe_rollout(pool_size: int, batch_percent: int = DEFAULT_BATCH_PERCENT) -> RolloutResult:
    """The fixed deploy for one pool."""
    plan = plan_rollout(pool_size, batch_percent)
    return run_rollout(pool_size, plan.batch_size, surge=plan.surge)
