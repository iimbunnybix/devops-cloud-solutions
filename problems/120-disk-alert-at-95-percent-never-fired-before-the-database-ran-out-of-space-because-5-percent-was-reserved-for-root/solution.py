"""Measure disk usage the way a non-root process experiences it.

ext4 reserves 5% of blocks for root by default. The disk alert computed
usage as (total - free) / total and paged above 95%. The database runs as an
unprivileged user, so it got "No space left on device" when only the
reserved 5% was left, which is exactly 95% by that formula: the alert could
never fire before the outage. This module keeps that formula and fixes it by
computing usage like `df` does, used / (used + available-to-non-root), and
by alerting on the hours left until a non-root writer is out of space.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

GIB = 1024 ** 3
EXT4_DEFAULT_RESERVED_FRACTION = 0.05
USAGE_ALERT_PERCENT = 95.0
# Page when the disk will be full for the database within this many hours.
HOURS_LEFT_ALERT = 12.0


@dataclass(frozen=True)
class DiskStats:
    """The three numbers statvfs() reports, in bytes."""
    total_bytes: int        # f_blocks: size of the filesystem
    free_bytes: int         # f_bfree: free blocks, including the root reserve
    available_bytes: int    # f_bavail: free blocks an unprivileged user may use


def disk_after_writing(total_bytes: int, written_bytes: int,
                       reserved_fraction: float = EXT4_DEFAULT_RESERVED_FRACTION) -> DiskStats:
    """Stats of a filesystem with `written_bytes` of data on it."""
    reserved_bytes = int(total_bytes * reserved_fraction)
    free_bytes = max(total_bytes - written_bytes, 0)
    available_bytes = max(free_bytes - reserved_bytes, 0)
    return DiskStats(total_bytes, free_bytes, available_bytes)


def database_can_write(stats: DiskStats, size_bytes: int) -> bool:
    """A non-root process may only use the available bytes, not the reserve."""
    return stats.available_bytes >= size_bytes


def naive_usage_percent(stats: DiskStats) -> float:
    """Original formula: share of all blocks that are not free.

    Tops out at (1 - reserve) = 95% from a non-root writer's point of view.
    """
    return (stats.total_bytes - stats.free_bytes) / stats.total_bytes * 100


def usage_percent(stats: DiskStats) -> float:
    """What `df` prints as Use%: used / (used + available), rounded up.

    The root reserve is left out of the denominator, so 100% means "a
    non-root process can no longer write", which is the moment that matters.
    """
    used_bytes = stats.total_bytes - stats.free_bytes
    usable_bytes = used_bytes + stats.available_bytes
    if usable_bytes == 0:
        return 100.0
    # df rounds up, so a nearly full disk is never shown as having room.
    return float(math.ceil(used_bytes * 100 / usable_bytes))


def hours_until_full(stats: DiskStats, growth_bytes_per_hour: float) -> float:
    """Hours until the available (non-root) space runs out at the current growth."""
    if growth_bytes_per_hour <= 0:
        return math.inf
    return stats.available_bytes / growth_bytes_per_hour


def naive_should_page(stats: DiskStats, growth_bytes_per_hour: float = 0.0) -> bool:
    """Original alert; growth is accepted only so both alerts share one signature."""
    return naive_usage_percent(stats) > USAGE_ALERT_PERCENT


def should_page(stats: DiskStats, growth_bytes_per_hour: float) -> bool:
    """Fixed alert: df-style usage over the limit, or full within HOURS_LEFT_ALERT."""
    if usage_percent(stats) > USAGE_ALERT_PERCENT:
        return True
    return hours_until_full(stats, growth_bytes_per_hour) < HOURS_LEFT_ALERT


def disk_at_hour(total_bytes: int, start_bytes: int, growth_bytes_per_hour: int,
                 hour: int) -> DiskStats:
    """Disk after `hour` hours of growth by a non-root writer.

    The writer cannot go past the root reserve, so data stops growing there:
    the disk then sits at 95% by the naive formula, forever.
    """
    writable_limit = total_bytes - int(total_bytes * EXT4_DEFAULT_RESERVED_FRACTION)
    written_bytes = min(start_bytes + hour * growth_bytes_per_hour, writable_limit)
    return disk_after_writing(total_bytes, written_bytes)


def first_page_hour(page: Callable[[DiskStats, float], bool], total_bytes: int, start_bytes: int,
                    growth_bytes_per_hour: int, max_hours: int) -> int | None:
    """Hour at which `page(stats, growth)` first returns True, or None."""
    for hour in range(max_hours + 1):
        stats = disk_at_hour(total_bytes, start_bytes, growth_bytes_per_hour, hour)
        if page(stats, growth_bytes_per_hour):
            return hour
    return None


def first_write_failure_hour(total_bytes: int, start_bytes: int,
                             growth_bytes_per_hour: int, max_hours: int) -> int | None:
    """Hour at which the database can no longer write the next hour's data."""
    for hour in range(max_hours + 1):
        stats = disk_at_hour(total_bytes, start_bytes, growth_bytes_per_hour, hour)
        if not database_can_write(stats, growth_bytes_per_hour):
            return hour
    return None
