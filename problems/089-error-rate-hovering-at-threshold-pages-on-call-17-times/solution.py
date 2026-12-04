"""Stop an alert from paging again and again while a metric hovers at its threshold.

The checkout error-rate alert used one threshold (5%) for both firing and
resolving. During a degraded hour the error rate wobbled between about 4% and
6%, so every evaluation that dipped under 5% resolved the alert and the next
one above it fired a brand-new page. On-call was paged dozens of times for a
single incident.

The fix adds hysteresis and a resolve delay: the alert fires above 5%, but it
only resolves after the value has stayed below a lower threshold (4%) for a
full resolve window (10 minutes). Brief dips no longer end the incident.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

EVALUATION_INTERVAL_SECONDS = 60
FIRE_THRESHOLD_PERCENT = 5.0
RESOLVE_THRESHOLD_PERCENT = 4.0
RESOLVE_AFTER_SECONDS = 10 * 60

# Simulated incident: normal traffic, one hour hovering around 5%, recovery.
HEALTHY_ERROR_PERCENT = 1.0
HOVER_CENTER_PERCENT = 5.0
HOVER_SPREAD_PERCENT = 1.5
HEALTHY_MINUTES_BEFORE = 10
INCIDENT_MINUTES = 60
HEALTHY_MINUTES_AFTER = 20


@dataclass(frozen=True)
class Sample:
    """One evaluation of the alert query at a point in (fake) time."""

    timestamp: int
    error_percent: float


@dataclass
class Notifications:
    """What the alert sent to the pager: one entry per page and per resolve."""

    pages: list[int] = field(default_factory=list)
    resolves: list[int] = field(default_factory=list)


def incident_series(seed: int = 7) -> list[Sample]:
    """A deterministic error-rate series: healthy, an hour around 5%, healthy."""
    rng = random.Random(seed)
    values: list[float] = []
    values.extend([HEALTHY_ERROR_PERCENT] * HEALTHY_MINUTES_BEFORE)
    for _ in range(INCIDENT_MINUTES):
        wobble = rng.uniform(-HOVER_SPREAD_PERCENT, HOVER_SPREAD_PERCENT)
        values.append(HOVER_CENTER_PERCENT + wobble)
    values.extend([HEALTHY_ERROR_PERCENT] * HEALTHY_MINUTES_AFTER)
    samples = []
    for index, value in enumerate(values):
        samples.append(Sample(index * EVALUATION_INTERVAL_SECONDS, value))
    return samples


def naive_evaluate(samples: list[Sample],
                   threshold: float = FIRE_THRESHOLD_PERCENT) -> Notifications:
    """Original rule: firing while value > threshold, resolved the moment it is not."""
    notifications = Notifications()
    firing = False
    for sample in samples:
        above = sample.error_percent > threshold
        if above and not firing:
            notifications.pages.append(sample.timestamp)
            firing = True
        elif not above and firing:
            notifications.resolves.append(sample.timestamp)
            firing = False
    return notifications


class HysteresisAlert:
    """Fires above one threshold; resolves only after a quiet period below a lower one."""

    def __init__(self, fire_threshold: float = FIRE_THRESHOLD_PERCENT,
                 resolve_threshold: float = RESOLVE_THRESHOLD_PERCENT,
                 resolve_after_seconds: int = RESOLVE_AFTER_SECONDS) -> None:
        if resolve_threshold > fire_threshold:
            raise ValueError("resolve threshold must not be above the fire threshold")
        self.fire_threshold = fire_threshold
        self.resolve_threshold = resolve_threshold
        self.resolve_after_seconds = resolve_after_seconds
        self.firing = False
        # When the value first went below the resolve threshold in the
        # current quiet streak; None while there is no such streak.
        self.quiet_since: int | None = None

    def observe(self, sample: Sample) -> str | None:
        """Feed one evaluation; return "page", "resolve" or None."""
        if not self.firing:
            return self._maybe_fire(sample)
        return self._maybe_resolve(sample)

    def _maybe_fire(self, sample: Sample) -> str | None:
        """While resolved, fire as soon as the value crosses the fire threshold."""
        if sample.error_percent > self.fire_threshold:
            self.firing = True
            self.quiet_since = None
            return "page"
        return None

    def _maybe_resolve(self, sample: Sample) -> str | None:
        """While firing, resolve only after a full quiet window below the lower threshold."""
        if sample.error_percent >= self.resolve_threshold:
            # Values between the two thresholds are "still bad": they
            # restart the quiet window instead of counting towards it.
            self.quiet_since = None
            return None
        if self.quiet_since is None:
            self.quiet_since = sample.timestamp
        if sample.timestamp - self.quiet_since >= self.resolve_after_seconds:
            self.firing = False
            self.quiet_since = None
            return "resolve"
        return None


def evaluate_with_hysteresis(samples: list[Sample],
                             alert: HysteresisAlert | None = None) -> Notifications:
    """Run the fixed alert over a series and collect its notifications."""
    if alert is None:
        alert = HysteresisAlert()
    notifications = Notifications()
    for sample in samples:
        action = alert.observe(sample)
        if action == "page":
            notifications.pages.append(sample.timestamp)
        elif action == "resolve":
            notifications.resolves.append(sample.timestamp)
    return notifications
