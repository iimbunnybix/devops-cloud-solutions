"""Count log errors by when they happened, not by when the log shipper delivered them.

The log alert counted ERROR lines that *arrived* in the last minute. When the
log shipper stalled for 20 minutes and then delivered its backlog in one go,
20 minutes of ordinary errors landed in one minute and paged on-call for an
outage that never happened. During a real outage inside a backlog, nothing
arrived, so the alert stayed silent exactly when it was needed.

The fix buckets lines by their event timestamp, judges a minute only once the
logs have caught up past it plus an allowed lateness (a watermark), and raises
a separate "logs delayed" signal when the newest log is older than that
allowance, so a blind monitor is visible instead of silent.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SECONDS_PER_MINUTE = 60
ERRORS_PER_MINUTE_THRESHOLD = 50   # more than 50 errors in one minute pages
ALLOWED_LATENESS_SECONDS = 120     # normal shipping delay is ~10 s; allow 2 minutes

OUTAGE = "outage"
LOGS_DELAYED = "logs_delayed"


@dataclass(frozen=True)
class LogLine:
    """One log line: when it was written, when the log system received it, its level."""
    event_time: float
    ingest_time: float
    is_error: bool


@dataclass(frozen=True)
class AlertEvent:
    """Something that pages: an outage minute (by event time) or delayed logs."""
    kind: str
    raised_at: float
    minute: int


def naive_pages(lines: list[LogLine], start: float, end: float) -> list[AlertEvent]:
    """Original rule: every minute, page if >50 ERROR lines arrived in the last minute."""
    events = []
    now = start
    while now <= end:
        arrived_errors = 0
        for line in lines:
            if line.is_error and now - SECONDS_PER_MINUTE < line.ingest_time <= now:
                arrived_errors += 1
        if arrived_errors > ERRORS_PER_MINUTE_THRESHOLD:
            events.append(AlertEvent(OUTAGE, now, int(now // SECONDS_PER_MINUTE)))
        now += SECONDS_PER_MINUTE
    return events


@dataclass
class EventTimeAlerter:
    """Error-rate alert on event-time minutes, evaluated behind a watermark."""
    first_minute: int
    errors_by_minute: dict[int, int] = field(default_factory=dict)
    newest_event_time: float | None = None
    next_minute: int = field(init=False)
    delayed: bool = False
    too_late_lines: int = 0

    def __post_init__(self) -> None:
        """Start judging minutes from the first minute we were asked to watch."""
        self.next_minute = self.first_minute

    def receive(self, line: LogLine) -> None:
        """Record one line as it arrives from the shipper."""
        minute = int(line.event_time // SECONDS_PER_MINUTE)
        # A minute that was already judged cannot change its verdict; count such
        # lines so lateness beyond the allowance is visible, not silently lost.
        if minute < self.next_minute:
            self.too_late_lines += 1
            return
        if line.is_error:
            self.errors_by_minute[minute] = self.errors_by_minute.get(minute, 0) + 1
        if self.newest_event_time is None or line.event_time > self.newest_event_time:
            self.newest_event_time = line.event_time

    def watermark(self) -> float | None:
        """Event time up to which we assume every log line has arrived."""
        if self.newest_event_time is None:
            return None
        return self.newest_event_time - ALLOWED_LATENESS_SECONDS

    def evaluate(self, now: float) -> list[AlertEvent]:
        """Judge every minute the watermark has passed, and check for delayed logs."""
        events = self._judge_complete_minutes(now)
        delayed_event = self._check_delay(now)
        if delayed_event is not None:
            events.append(delayed_event)
        return events

    def _judge_complete_minutes(self, now: float) -> list[AlertEvent]:
        """Page for each complete minute whose error count is above the threshold."""
        events = []
        watermark = self.watermark()
        while watermark is not None and (self.next_minute + 1) * SECONDS_PER_MINUTE <= watermark:
            errors = self.errors_by_minute.pop(self.next_minute, 0)
            if errors > ERRORS_PER_MINUTE_THRESHOLD:
                events.append(AlertEvent(OUTAGE, now, self.next_minute))
            self.next_minute += 1
        return events

    def _check_delay(self, now: float) -> AlertEvent | None:
        """Raise LOGS_DELAYED once when the newest log falls too far behind the clock."""
        # With no logs at all yet, measure from when watching started: a shipper
        # that never delivers anything is the most delayed of all.
        if self.newest_event_time is None:
            newest = float(self.first_minute * SECONDS_PER_MINUTE)
        else:
            newest = self.newest_event_time
        is_delayed = now - newest > ALLOWED_LATENESS_SECONDS
        # Only the change to "delayed" pages; staying delayed is the same incident.
        event = None
        if is_delayed and not self.delayed:
            event = AlertEvent(LOGS_DELAYED, now, int(now // SECONDS_PER_MINUTE))
        self.delayed = is_delayed
        return event


def event_time_pages(lines: list[LogLine], start: float, end: float) -> list[AlertEvent]:
    """Run the fixed alert once a minute, feeding lines in the order they arrived."""
    alerter = EventTimeAlerter(first_minute=int(start // SECONDS_PER_MINUTE))
    pending = sorted(lines, key=lambda line: line.ingest_time)
    position = 0
    events = []
    now = start
    while now <= end:
        while position < len(pending) and pending[position].ingest_time <= now:
            alerter.receive(pending[position])
            position += 1
        events.extend(alerter.evaluate(now))
        now += SECONDS_PER_MINUTE
    return events
