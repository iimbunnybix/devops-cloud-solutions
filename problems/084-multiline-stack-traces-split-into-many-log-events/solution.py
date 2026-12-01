"""Join multi-line stack traces into one log event before they are indexed.

The log shipper treated every line as its own event. One Python traceback with
14 frames became 31 events, all tagged ERROR (unlabelled stderr lines default
to ERROR), so error-rate alerts fired about 30 times too often, and the
exception line ("ValueError: card declined") was indexed apart from the
request that raised it. This aggregator starts a new event only on a line that
begins with a timestamp and a level; every other line (indented frames,
"Traceback", "Caused by:", "at ...", the exception line) is appended to the
open event. Events are capped in lines and bytes, and an idle timeout on an
injected clock flushes the last event so it is never held forever.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

DEFAULT_MAX_LINES = 200
DEFAULT_MAX_BYTES = 32 * 1024
DEFAULT_IDLE_TIMEOUT_SECONDS = 2.0
UNLABELLED_LEVEL = "ERROR"     # what the old shipper assumed for stderr lines
UNKNOWN_LEVEL = "UNKNOWN"      # level of an event that did not start with a header

# "2026-11-30 10:00:01,123 ERROR ..." or "2026-11-30T10:00:01.123Z [WARN] ..."
START_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?\s+"
    r"\[?(?P<level>DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL|FATAL)\]?\b")
# "ValueError: x" (Python) or "java.lang.IllegalStateException: x" (Java).
EXCEPTION_PATTERN = re.compile(r"^(?P<name>[A-Za-z_][\w.$]*(?:Error|Exception))\b")


@dataclass
class LogEvent:
    """One indexed log event, possibly made of several physical lines."""

    level: str
    lines: list[str] = field(default_factory=list)
    byte_size: int = 0
    dropped_lines: int = 0       # continuation lines cut off by the caps
    header_cut: bool = False     # the first line alone was longer than max_bytes

    @property
    def message(self) -> str:
        """The full event text, lines joined with newlines."""
        return "\n".join(self.lines)

    @property
    def truncated(self) -> bool:
        """True when the caps cut off part of the event."""
        return self.dropped_lines > 0 or self.header_cut


def start_line_level(line: str) -> str | None:
    """Return the level if ``line`` begins a new event, otherwise None."""
    match = START_PATTERN.match(line)
    if match is None:
        return None
    return match.group("level")


def exception_name(event: LogEvent) -> str | None:
    """Name of the first exception in the event (used to group errors)."""
    for line in event.lines[1:]:
        match = EXCEPTION_PATTERN.match(line)
        if match is not None:
            return match.group("name")
    return None


def count_level(events: list[LogEvent], level: str) -> int:
    """How many events have this level (what an error-rate alert counts)."""
    return sum(1 for event in events if event.level == level)


# --- original version ----------------------------------------------------
def naive_events(lines: list[str]) -> list[LogEvent]:
    """The bug: one event per line; lines without a level are assumed ERROR."""
    events = []
    for line in lines:
        level = start_line_level(line) or UNLABELLED_LEVEL
        events.append(LogEvent(level, [line], len(line.encode("utf-8"))))
    return events


# --- fixed version -------------------------------------------------------
class MultilineAggregator:
    """Streaming joiner: feed lines with a timestamp, collect finished events."""

    def __init__(self, max_lines: int = DEFAULT_MAX_LINES, max_bytes: int = DEFAULT_MAX_BYTES,
                 idle_timeout: float = DEFAULT_IDLE_TIMEOUT_SECONDS) -> None:
        if max_lines < 1 or max_bytes < 1:
            raise ValueError("max_lines and max_bytes must be at least 1")
        if not math.isfinite(idle_timeout) or idle_timeout <= 0:
            raise ValueError("idle_timeout must be a positive number of seconds")
        self.max_lines = max_lines
        self.max_bytes = max_bytes
        self.idle_timeout = idle_timeout
        self.current: LogEvent | None = None
        self.last_line_at = 0.0

    def feed(self, line: str, now: float) -> list[LogEvent]:
        """Add one line; return the events this line completed (0 or more)."""
        if not isinstance(line, str):
            raise TypeError("line must be a str")
        finished = self.poll(now)
        line = line.rstrip("\r\n")
        level = start_line_level(line)
        if level is not None or self.current is None:
            # WHY: a header line always starts a new event. A continuation with
            # nothing open (stream started mid-trace) starts its own event so
            # the lines after it still stay together.
            if self.current is not None:
                finished.append(self.current)
            self.current = LogEvent(level or UNKNOWN_LEVEL)
        self._append(line)
        self.last_line_at = now
        return finished

    def _append(self, line: str) -> None:
        """Append to the open event unless that would break a cap."""
        event = self.current
        # +1 for the newline that will join this line to the previous one.
        size = len(line.encode("utf-8")) + (1 if event.lines else 0)
        if not event.lines:
            # WHY: always keep the header, cut to max_bytes if it is huge.
            encoded = line.encode("utf-8")
            if len(encoded) > self.max_bytes:
                line = encoded[:self.max_bytes].decode("utf-8", "ignore")
                event.header_cut = True
            size = len(line.encode("utf-8"))
        elif len(event.lines) >= self.max_lines or event.byte_size + size > self.max_bytes:
            # WHY: a runaway trace must not grow memory or the index without
            # bound; keep the head and count what was dropped.
            event.dropped_lines += 1
            return
        event.lines.append(line)
        event.byte_size += size

    def poll(self, now: float) -> list[LogEvent]:
        """Flush the open event if no line arrived for ``idle_timeout`` seconds.

        Call this periodically (e.g. every second) so the last trace before a
        quiet period is shipped instead of waiting for the next line.
        """
        if not math.isfinite(now):
            raise ValueError("now must be a finite number")
        if self.current is not None and now - self.last_line_at >= self.idle_timeout:
            return self.close()
        return []

    def close(self) -> list[LogEvent]:
        """Flush whatever is open (on shutdown or end of file)."""
        if self.current is None:
            return []
        finished = [self.current]
        self.current = None
        return finished
