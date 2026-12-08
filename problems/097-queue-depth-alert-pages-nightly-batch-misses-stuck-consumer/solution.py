"""Alert on how long messages have waited, not on how many are waiting.

The order-events queue paged when it held more than 10,000 messages. Every
night a planned batch job dumps 60,000 messages that drain in under 7 minutes,
so on-call was paged every night for nothing. When the consumer really got
stuck during a quiet afternoon (2 messages per second), the queue needed
84 minutes to pass 10,000 and customers waited the whole time. Depth says
nothing about delay: it depends on traffic volume. This module alerts on the
age of the oldest unprocessed message, which is exactly the delay customers
feel and is independent of how busy the queue is.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

DEPTH_THRESHOLD = 10_000        # the original rule: page above this many messages
MAX_MESSAGE_AGE_S = 900         # SLO: every message is processed within 15 minutes


@dataclass
class WorkQueue:
    """A FIFO queue that remembers when each waiting message was enqueued."""
    enqueued_at: deque[float] = field(default_factory=deque)

    def publish(self, now: float, count: int) -> None:
        """Add ``count`` messages enqueued at time ``now``."""
        for _ in range(count):
            self.enqueued_at.append(now)

    def consume(self, max_messages: int) -> int:
        """Remove up to ``max_messages`` from the front; return how many were taken."""
        taken = 0
        while taken < max_messages and self.enqueued_at:
            self.enqueued_at.popleft()
            taken += 1
        return taken

    def depth(self) -> int:
        """Number of messages waiting."""
        return len(self.enqueued_at)

    def oldest_age(self, now: float) -> float:
        """Seconds the oldest waiting message has waited (0 if the queue is empty)."""
        if not self.enqueued_at:
            return 0.0
        return now - self.enqueued_at[0]


def naive_depth_alert(queue: WorkQueue, now: float) -> bool:
    """Original rule: page when too many messages are waiting."""
    return queue.depth() > DEPTH_THRESHOLD


def oldest_message_age_alert(queue: WorkQueue, now: float) -> bool:
    """Fixed rule: page when the oldest message has waited longer than the SLO.

    WHY age: a big but fast-draining backlog keeps every message young, while a
    stuck consumer makes the oldest message age one second per second no matter
    how little traffic there is.
    """
    return queue.oldest_age(now) > MAX_MESSAGE_AGE_S


def estimated_drain_seconds(queue: WorkQueue, consume_rate_per_s: float) -> float:
    """How long the current backlog takes to clear at the observed consume rate.

    Useful on the dashboard next to the age alert: a rate of zero means the
    backlog never clears, which is what a stuck consumer looks like.
    """
    if queue.depth() == 0:
        return 0.0
    if consume_rate_per_s <= 0:
        return float("inf")
    return queue.depth() / consume_rate_per_s
