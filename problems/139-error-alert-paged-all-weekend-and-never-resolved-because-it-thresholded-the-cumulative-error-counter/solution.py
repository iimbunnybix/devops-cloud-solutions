"""Alert on how fast an error counter grows, not on its all-time total.

The error alert was written as ``errors_total > 100``. ``errors_total`` is a
cumulative counter: it only goes up, and it restarts from 0 when the process
restarts. So a healthy pod that had slowly collected 100 errors over a week
fired forever (the alert could never resolve), while a broken pod that
crash-looped every few minutes never got to 100 and never fired.

The fix computes the *increase* of the counter over a recent time window from
its samples, treating any drop in value as a process restart (a counter reset),
and alerts when that increase is above a threshold.
"""
from __future__ import annotations

from dataclasses import dataclass

NAIVE_TOTAL_THRESHOLD = 100        # the original rule: errors_total > 100
WINDOW_SECONDS = 5 * 60            # look at the last 5 minutes of samples
INCREASE_THRESHOLD = 20            # more than 20 new errors in 5 minutes pages


@dataclass(frozen=True)
class Sample:
    """One scrape of a counter: when it was read and the value it had."""
    timestamp: float
    value: float


def naive_is_firing(samples: list[Sample],
                    threshold: float = NAIVE_TOTAL_THRESHOLD) -> bool:
    """The original rule: fire while the latest raw counter value is above the threshold."""
    if not samples:
        return False
    return samples[-1].value > threshold


def samples_in_window(samples: list[Sample], now: float,
                      window_seconds: float) -> list[Sample]:
    """Samples taken within the last ``window_seconds`` up to ``now``, oldest first."""
    window_start = now - window_seconds
    selected = []
    for sample in samples:
        if window_start <= sample.timestamp <= now:
            selected.append(sample)
    return selected


def increase(samples: list[Sample]) -> float:
    """How much the counter grew across these consecutive samples.

    A counter never goes down on its own, so a drop means the process restarted
    and the counter began again from 0. The errors counted since that restart
    are the new value itself, not the (negative) difference.
    """
    total = 0.0
    for previous, current in zip(samples, samples[1:]):
        if current.value >= previous.value:
            total += current.value - previous.value
        else:
            total += current.value
    return total


def windowed_increase(samples: list[Sample], now: float,
                      window_seconds: float = WINDOW_SECONDS) -> float:
    """Increase of the counter over the last window (0 with fewer than 2 samples)."""
    return increase(samples_in_window(samples, now, window_seconds))


def is_firing(samples: list[Sample], now: float,
              window_seconds: float = WINDOW_SECONDS,
              threshold: float = INCREASE_THRESHOLD) -> bool:
    """The fixed rule: fire when more than ``threshold`` errors happened in the window."""
    return windowed_increase(samples, now, window_seconds) > threshold


def firing_minutes(samples: list[Sample], start: float, end: float,
                   step_seconds: float, rule: str) -> int:
    """Count evaluation steps between start and end at which the chosen rule fires.

    ``rule`` is "naive" or "windowed"; the alert manager evaluates every step.
    """
    count = 0
    now = start
    while now <= end:
        seen = [sample for sample in samples if sample.timestamp <= now]
        if rule == "naive":
            firing = naive_is_firing(seen)
        else:
            firing = is_firing(seen, now)
        if firing:
            count += 1
        now += step_seconds
    return count
