"""Log retention by total bytes instead of by file count.

The original cleanup job kept the newest 7 rotated log files and deleted the
rest. That bounds the NUMBER of files, not the disk they use: one day with
debug logging produced a file 40 times larger than usual, the 7 kept files no
longer fit on the volume, and the disk filled while the job reported success.
This module keeps files newest-first only while their total size fits a byte
budget, always keeps the active file, and raises an alert when the active
file alone is bigger than the budget (deleting history cannot help then).
"""
from __future__ import annotations

from dataclasses import dataclass

MEBIBYTE = 1024 * 1024
DEFAULT_KEEP_FILES = 7


@dataclass(frozen=True)
class LogFile:
    """One log file on the volume. Higher ``rotated_at`` means newer."""

    name: str
    size_bytes: int
    rotated_at: int
    is_active: bool = False


@dataclass(frozen=True)
class RetentionPlan:
    """What the cleanup job decided."""

    keep: list[LogFile]
    delete: list[LogFile]
    alert: str | None = None

    def kept_bytes(self) -> int:
        """Disk the kept files still use."""
        return total_size(self.keep)


def total_size(files: list[LogFile]) -> int:
    """Sum of file sizes in bytes."""
    total = 0
    for log_file in files:
        total += log_file.size_bytes
    return total


def newest_first(files: list[LogFile]) -> list[LogFile]:
    """Sort so the most recently rotated file comes first."""
    return sorted(files, key=lambda log_file: log_file.rotated_at, reverse=True)


def naive_count_retention(files: list[LogFile],
                          keep_files: int = DEFAULT_KEEP_FILES) -> RetentionPlan:
    """Original job: keep the newest ``keep_files`` files, whatever their size."""
    ordered = newest_first(files)
    return RetentionPlan(keep=ordered[:keep_files], delete=ordered[keep_files:])


def split_active(files: list[LogFile]) -> tuple[list[LogFile], list[LogFile]]:
    """Separate the file the app is still writing from rotated files."""
    active = []
    rotated = []
    for log_file in files:
        if log_file.is_active:
            active.append(log_file)
        else:
            rotated.append(log_file)
    return active, rotated


def budget_retention(files: list[LogFile], budget_bytes: int,
                     max_files: int = DEFAULT_KEEP_FILES) -> RetentionPlan:
    """Keep the newest rotated files that fit in ``budget_bytes`` together.

    The active file is never deleted: the process still holds it open, so
    unlinking it would not free space (see the deleted-open-files problem).
    Its size is charged against the budget first. Older files are kept until
    the next one would push the total over the budget; from that file on,
    everything older is deleted, so history is always a contiguous recent
    window with no gaps. ``max_files`` still caps the count as before.
    """
    if budget_bytes <= 0:
        raise ValueError("budget_bytes must be positive")
    active, rotated = split_active(files)
    used_bytes = total_size(active)
    keep = list(active)
    delete = []
    window_closed = False
    for log_file in newest_first(rotated):
        fits = used_bytes + log_file.size_bytes <= budget_bytes
        has_room_in_count = len(keep) < max_files
        if window_closed or not fits or not has_room_in_count:
            # Stop at the first file that does not fit, so we never keep an
            # older file while deleting a newer one.
            window_closed = True
            delete.append(log_file)
            continue
        keep.append(log_file)
        used_bytes += log_file.size_bytes
    alert = active_file_alert(active, budget_bytes)
    return RetentionPlan(keep=keep, delete=delete, alert=alert)


def active_file_alert(active: list[LogFile], budget_bytes: int) -> str | None:
    """Alert text when the active file alone exceeds the budget.

    No amount of deleting old logs fixes that: someone has to turn the log
    level down or rotate the file, so a human must be told.
    """
    active_bytes = total_size(active)
    if active_bytes <= budget_bytes:
        return None
    return (f"active log uses {active_bytes // MEBIBYTE} MiB, over the "
            f"{budget_bytes // MEBIBYTE} MiB log budget; check log level")
