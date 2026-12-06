"""Roll configuration out region by region, so one bad change cannot break every region.

Code deploys went through canaries, but the routing-rules config was pushed to
every region at the same moment by a "fast path" tool. One bad rule therefore
broke all regions at once, and there was no healthy region left to compare
against or to fail over to.

``staged_rollout`` pushes a config change in waves of regions (smallest first),
watches every changed region for a while after each wave, and automatically
puts each region's previous config back as soon as errors rise. A bad change
now hurts only the first, small wave for a couple of minutes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

# A region is unhealthy when its error rate rises this much above the rate it
# had before the change (absolute fraction, 0.02 = 2 percentage points).
ERROR_RATE_INCREASE_LIMIT = 0.02
# Two bad minutes in a row, so one noisy minute does not roll back a good change.
BAD_MINUTES_TO_HALT = 2
# How long to watch after each wave before starting the next one.
BAKE_MINUTES = 10
# The first wave must be small: it is the blast radius of a bad change.
MAX_FIRST_WAVE_SHARE = 0.10


class Fleet(Protocol):
    """What the rollout needs from the platform (real API or a test fake)."""

    def current_config(self, region: str) -> str:
        """Config version a region runs right now."""

    def apply(self, region: str, config: str) -> None:
        """Make a region run the given config version."""

    def error_rate(self, region: str) -> float:
        """Fraction of the region's requests that failed in the last minute."""

    def wait_one_minute(self) -> None:
        """Let one minute pass (a real sleep, or a fake clock in tests)."""


@dataclass
class RolloutResult:
    """What happened during one rollout."""

    completed: bool
    changed_regions: list[str] = field(default_factory=list)
    rolled_back_regions: list[str] = field(default_factory=list)
    halted_in_wave: int | None = None
    minutes_taken: int = 0


def naive_push_everywhere(fleet: Fleet, regions: list[str], new_config: str) -> RolloutResult:
    """The original fast path: every region gets the new config at once."""
    for region in regions:
        fleet.apply(region, new_config)
    return RolloutResult(completed=True, changed_regions=list(regions))


def validate_waves(waves: list[list[str]], traffic_share: dict[str, float]) -> None:
    """Reject a wave plan that misses a region, repeats one, or starts too big."""
    if not waves:
        raise ValueError("a rollout needs at least one wave")
    planned: list[str] = []
    for wave in waves:
        if not wave:
            raise ValueError("a wave must contain at least one region")
        planned.extend(wave)
    if len(planned) != len(set(planned)):
        raise ValueError("a region appears in more than one wave")
    if set(planned) != set(traffic_share):
        missing = sorted(set(traffic_share) - set(planned))
        raise ValueError(f"wave plan does not match the fleet; missing: {missing}")
    first_wave_share = sum(traffic_share[region] for region in waves[0])
    if first_wave_share > MAX_FIRST_WAVE_SHARE:
        raise ValueError(f"first wave carries {first_wave_share:.0%} of traffic; "
                         f"limit is {MAX_FIRST_WAVE_SHARE:.0%}")


def bake(fleet: Fleet, baseline_error_rate: dict[str, float]) -> tuple[bool, int]:
    """Watch every changed region for BAKE_MINUTES.

    Returns (healthy, minutes_waited). Stops early as soon as any region has
    been bad for BAD_MINUTES_TO_HALT minutes in a row.
    """
    bad_streak = {region: 0 for region in baseline_error_rate}
    for minute in range(1, BAKE_MINUTES + 1):
        fleet.wait_one_minute()
        for region, baseline in baseline_error_rate.items():
            # WHY: compare with the region's own rate before the change, so a
            # region that always has some errors is not blamed on the new config.
            if fleet.error_rate(region) > baseline + ERROR_RATE_INCREASE_LIMIT:
                bad_streak[region] += 1
            else:
                bad_streak[region] = 0
            if bad_streak[region] >= BAD_MINUTES_TO_HALT:
                return False, minute
    return True, BAKE_MINUTES


def roll_back(fleet: Fleet, previous_config: dict[str, str]) -> list[str]:
    """Put every changed region back on the config it had before, newest first."""
    rolled_back: list[str] = []
    for region in reversed(list(previous_config)):
        # WHY: regions may have run different versions before; restore each
        # one's own previous version rather than one global "old" config.
        fleet.apply(region, previous_config[region])
        rolled_back.append(region)
    return rolled_back


def staged_rollout(fleet: Fleet, waves: list[list[str]],
                   traffic_share: dict[str, float], new_config: str) -> RolloutResult:
    """Push ``new_config`` wave by wave and roll everything back on the first sign of harm."""
    validate_waves(waves, traffic_share)
    previous_config: dict[str, str] = {}
    baseline_error_rate: dict[str, float] = {}
    result = RolloutResult(completed=False)
    for wave_number, wave in enumerate(waves, start=1):
        for region in wave:
            previous_config[region] = fleet.current_config(region)
            baseline_error_rate[region] = fleet.error_rate(region)
            fleet.apply(region, new_config)
            result.changed_regions.append(region)
        # WHY: watch all regions changed so far, not only this wave; some bad
        # configs only fail later (a cache expiring, a daily job running).
        healthy, minutes = bake(fleet, baseline_error_rate)
        result.minutes_taken += minutes
        if not healthy:
            result.rolled_back_regions = roll_back(fleet, previous_config)
            result.halted_in_wave = wave_number
            return result
    result.completed = True
    return result
