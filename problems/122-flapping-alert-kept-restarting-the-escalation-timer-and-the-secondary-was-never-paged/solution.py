"""Escalate a page on a clock that alert flapping cannot reset.

The paging system escalated from the primary to the secondary on-call after 15
unacknowledged minutes, but it restarted that timer every time the alert fired
again. During an outage the alert flapped (resolved for a minute, then fired
again every five minutes), the primary's phone was dead, and the secondary was
never paged. This version keys incidents by the alert's dedup key, anchors the
escalation clock to the first unacknowledged trigger, lets only an
acknowledgement stop escalation, and reuses the incident when the alert
re-fires shortly after resolving.
"""
from __future__ import annotations

from dataclasses import dataclass

SECONDS_PER_MINUTE = 60
# Each level gets this long to acknowledge before the next level is paged.
ESCALATE_AFTER_SECONDS = 15 * SECONDS_PER_MINUTE
# A re-fire within this long after a resolve is the same incident, not a new one.
REOPEN_WINDOW_SECONDS = 10 * SECONDS_PER_MINUTE
ESCALATION_CHAIN = ("primary", "secondary", "engineering-manager")

# (time in seconds, who was paged)
Page = tuple[int, str]


@dataclass
class Incident:
    """One ongoing problem, however many times its alert fires and resolves."""
    first_trigger_at: int
    paged_level: int = 0
    firing: bool = True
    acknowledged: bool = False
    resolved_at: int | None = None


def level_due(elapsed_seconds: int) -> int:
    """Which escalation level should have been paged after this much time."""
    level = elapsed_seconds // ESCALATE_AFTER_SECONDS
    return min(level, len(ESCALATION_CHAIN) - 1)


class NaiveEscalator:
    """Original policy: every trigger starts a fresh incident and a fresh timer."""

    def __init__(self) -> None:
        self.incidents: dict[str, Incident] = {}
        self.pages: list[Page] = []

    def trigger(self, key: str, now: int) -> None:
        # The bug: a re-fire overwrites the incident, so the clock restarts at zero.
        self.incidents[key] = Incident(first_trigger_at=now)
        self.pages.append((now, ESCALATION_CHAIN[0]))

    def resolve(self, key: str, now: int) -> None:
        self.incidents.pop(key, None)

    def acknowledge(self, key: str, now: int) -> None:
        if key in self.incidents:
            self.incidents[key].acknowledged = True

    def tick(self, now: int) -> None:
        for incident in self.incidents.values():
            _escalate_if_due(incident, now, self.pages)


def _escalate_if_due(incident: Incident, now: int, pages: list[Page]) -> None:
    """Page every level that has become due and has not been paged yet."""
    if incident.acknowledged or not incident.firing:
        return
    target_level = level_due(now - incident.first_trigger_at)
    while incident.paged_level < target_level:
        incident.paged_level += 1
        pages.append((now, ESCALATION_CHAIN[incident.paged_level]))


class Escalator:
    """Fixed policy: one incident per dedup key, clock anchored to its first trigger."""

    def __init__(self) -> None:
        self.incidents: dict[str, Incident] = {}
        self.pages: list[Page] = []

    def trigger(self, key: str, now: int) -> None:
        """Open an incident, or mark an existing/recently resolved one as firing again."""
        incident = self.incidents.get(key)
        if incident is not None and self._is_same_incident(incident, now):
            # Keep first_trigger_at and paged_level: flapping must not reset escalation.
            incident.firing = True
            incident.resolved_at = None
            return
        self.incidents[key] = Incident(first_trigger_at=now)
        self.pages.append((now, ESCALATION_CHAIN[0]))

    def _is_same_incident(self, incident: Incident, now: int) -> bool:
        """Still firing, or resolved so recently that this is the same outage."""
        if incident.firing:
            return True
        return now - incident.resolved_at <= REOPEN_WINDOW_SECONDS

    def resolve(self, key: str, now: int) -> None:
        """Pause escalation but remember the incident in case it re-fires soon."""
        incident = self.incidents.get(key)
        if incident is not None:
            incident.firing = False
            incident.resolved_at = now

    def acknowledge(self, key: str, now: int) -> None:
        """A human has it: the only thing that stops escalation."""
        incident = self.incidents.get(key)
        if incident is not None:
            incident.acknowledged = True

    def tick(self, now: int) -> None:
        """Called every minute by the scheduler to page any level now due."""
        for incident in self.incidents.values():
            _escalate_if_due(incident, now, self.pages)


def run_flapping_outage(escalator: NaiveEscalator | Escalator, key: str, total_minutes: int,
                        flap_period_minutes: int, resolved_minutes: int) -> list[Page]:
    """Replay an outage whose alert resolves briefly and re-fires every period.

    The alert fires at minute 0, resolves for `resolved_minutes` at the end of
    each period, and nobody acknowledges. Returns every page sent.
    """
    for minute in range(total_minutes + 1):
        now = minute * SECONDS_PER_MINUTE
        position_in_period = minute % flap_period_minutes
        if position_in_period == 0:
            escalator.trigger(key, now)
        elif position_in_period == flap_period_minutes - resolved_minutes:
            escalator.resolve(key, now)
        escalator.tick(now)
    return escalator.pages
