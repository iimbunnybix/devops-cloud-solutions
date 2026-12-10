"""Make an acknowledged page expire and escalate instead of silencing an incident.

The paging system treated "acknowledged" as "handled until resolved". The
on-call engineer acknowledged a warning at 02:04 from bed and fell back
asleep; the incident turned critical at 02:40 and lasted until 05:10 with
no further page to anyone. The fix gives an acknowledgement a time limit,
breaks it when the severity rises, and escalates to the secondary when a
page is not acknowledged in time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

ACK_TIMEOUT = timedelta(minutes=30)          # an ack must be renewed this often
ESCALATION_TIMEOUT = timedelta(minutes=15)   # unacked page -> page the secondary
SEVERITY_RANK = {"resolved": 0, "warning": 1, "critical": 2}
PRIMARY = "primary"
SECONDARY = "secondary"


@dataclass(frozen=True)
class Page:
    at: datetime
    recipient: str
    reason: str


@dataclass
class NaiveIncident:
    """Original behaviour: one page, then silence once anyone acknowledges."""
    pages: list[Page] = field(default_factory=list)
    acknowledged: bool = False
    firing: bool = False

    def tick(self, now: datetime, severity: str) -> None:
        """Called every evaluation interval with the alert's current severity."""
        if severity == "resolved":
            self.firing = False
            self.acknowledged = False
            return
        if not self.firing:
            self.firing = True
            self.pages.append(Page(now, PRIMARY, "triggered"))

    def acknowledge(self, now: datetime) -> None:
        self.acknowledged = True


@dataclass
class Incident:
    """Fixed behaviour: acks expire, rising severity re-pages, silence escalates."""
    pages: list[Page] = field(default_factory=list)
    firing: bool = False
    acked_at: datetime | None = None
    acked_severity: str = "resolved"
    last_page_at: datetime | None = None
    escalated: bool = False

    def acknowledge(self, now: datetime, severity: str) -> None:
        """Record who acked what: the ack covers this severity only."""
        self.acked_at = now
        self.acked_severity = severity
        self.escalated = False

    def tick(self, now: datetime, severity: str) -> None:
        """Called every evaluation interval with the alert's current severity."""
        if severity == "resolved":
            self._reset()
            return
        if not self.firing:
            self.firing = True
            self._page(now, PRIMARY, "triggered")
            return
        if self.acked_at is not None:
            self._check_ack_still_valid(now, severity)
        else:
            self._escalate_if_ignored(now)

    def _check_ack_still_valid(self, now: datetime, severity: str) -> None:
        """Break the ack if the incident got worse or nobody renewed it."""
        # The engineer agreed to handle a warning, not an outage.
        if SEVERITY_RANK[severity] > SEVERITY_RANK[self.acked_severity]:
            self.acked_at = None
            self._page(now, PRIMARY, f"severity rose to {severity}")
        # An ack is a promise someone is working on it right now; if it is
        # not renewed, assume they are not (asleep, phone died, got pulled away).
        elif now - self.acked_at >= ACK_TIMEOUT:
            self.acked_at = None
            self._page(now, PRIMARY, "acknowledgement expired")

    def _escalate_if_ignored(self, now: datetime) -> None:
        """Page the secondary once if the last page went unanswered."""
        if self.escalated or self.last_page_at is None:
            return
        if now - self.last_page_at >= ESCALATION_TIMEOUT:
            self.escalated = True
            self._page(now, SECONDARY, "primary did not acknowledge")

    def _page(self, now: datetime, recipient: str, reason: str) -> None:
        self.pages.append(Page(now, recipient, reason))
        self.last_page_at = now

    def _reset(self) -> None:
        """Incident over: the next firing starts from scratch."""
        self.firing = False
        self.acked_at = None
        self.acked_severity = "resolved"
        self.last_page_at = None
        self.escalated = False
