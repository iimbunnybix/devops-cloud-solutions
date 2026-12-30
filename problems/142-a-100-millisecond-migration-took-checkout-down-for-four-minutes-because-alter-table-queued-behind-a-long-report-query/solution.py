"""Stop a fast schema migration from freezing a busy table while it waits for its lock.

``ALTER TABLE orders ADD COLUMN ...`` runs in milliseconds but needs an
ACCESS EXCLUSIVE lock. A report query was reading ``orders``, so the ALTER
waited, and PostgreSQL queues every later lock request on the table behind a
waiting one. Every checkout query then waited too, until the report finished
four minutes later.

The fix runs the migration with ``lock_timeout``: if the lock is not granted
within 2 seconds it gives up (letting the queue drain) and retries later with
a pause between attempts. Times are integer milliseconds so the tests are
exact.
"""
from __future__ import annotations

from dataclasses import dataclass, field

LOCK_TIMEOUT_MS = 2_000
RETRY_PAUSE_MS = 30_000
MAX_ATTEMPTS = 10
APP_QUERY_TIMEOUT_MS = 5_000


@dataclass(frozen=True)
class BlockedWindow:
    """While the ALTER waits for or holds its lock, new queries on the table queue."""
    start_ms: int
    end_ms: int


@dataclass
class MigrationResult:
    applied: bool
    attempts: int
    windows: list[BlockedWindow] = field(default_factory=list)


def lock_attempt(request_ms: int, readers_done_ms: int, alter_ms: int,
                 lock_timeout_ms: int | None) -> tuple[bool, BlockedWindow]:
    """One try at the exclusive lock.

    The lock is granted once the queries already holding the table finish
    (``readers_done_ms``). Without a lock timeout it waits as long as that
    takes; with one, it gives up after ``lock_timeout_ms``.
    """
    wait_ms = max(0, readers_done_ms - request_ms)
    if lock_timeout_ms is not None and wait_ms > lock_timeout_ms:
        return False, BlockedWindow(request_ms, request_ms + lock_timeout_ms)
    granted_ms = request_ms + wait_ms
    return True, BlockedWindow(request_ms, granted_ms + alter_ms)


def naive_migrate(start_ms: int, readers_done_ms: int, alter_ms: int) -> MigrationResult:
    """Original: one attempt that waits for the lock as long as it takes."""
    applied, window = lock_attempt(start_ms, readers_done_ms, alter_ms, lock_timeout_ms=None)
    return MigrationResult(applied, 1, [window])


def migrate_with_lock_timeout(start_ms: int, readers_done_ms: int, alter_ms: int,
                              lock_timeout_ms: int = LOCK_TIMEOUT_MS,
                              retry_pause_ms: int = RETRY_PAUSE_MS,
                              max_attempts: int = MAX_ATTEMPTS) -> MigrationResult:
    """Fix: short lock waits, paused retries, and a clear failure if it never gets in."""
    result = MigrationResult(applied=False, attempts=0)
    request_ms = start_ms
    while result.attempts < max_attempts:
        result.attempts += 1
        applied, window = lock_attempt(request_ms, readers_done_ms, alter_ms, lock_timeout_ms)
        result.windows.append(window)
        if applied:
            result.applied = True
            return result
        # Pause between attempts so the queued checkout traffic drains.
        request_ms = window.end_ms + retry_pause_ms
    return result


def query_latency_ms(arrival_ms: int, query_ms: int, windows: list[BlockedWindow]) -> int:
    """A checkout query arriving inside a blocked window waits until it ends."""
    start_ms = arrival_ms
    for window in windows:
        if window.start_ms <= start_ms < window.end_ms:
            start_ms = window.end_ms
    return start_ms - arrival_ms + query_ms


@dataclass
class TrafficReport:
    total: int
    timed_out: int
    worst_latency_ms: int


def checkout_traffic(windows: list[BlockedWindow], duration_ms: int, every_ms: int,
                     query_ms: int, timeout_ms: int = APP_QUERY_TIMEOUT_MS) -> TrafficReport:
    """Replay steady checkout queries against the blocked windows."""
    report = TrafficReport(total=0, timed_out=0, worst_latency_ms=0)
    for arrival_ms in range(0, duration_ms, every_ms):
        latency = query_latency_ms(arrival_ms, query_ms, windows)
        report.total += 1
        report.worst_latency_ms = max(report.worst_latency_ms, latency)
        if latency > timeout_ms:
            report.timed_out += 1
    return report
