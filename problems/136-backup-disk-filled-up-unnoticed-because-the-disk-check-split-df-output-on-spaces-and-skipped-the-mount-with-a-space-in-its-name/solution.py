"""Check disk usage from the mount table and statvfs, not by splitting df text.

The fleet's disk check ran ``df`` and split every line on whitespace, taking
the last field as the mount point and the one before it as "Use%". The backup
volume was mounted at "/srv/nightly backups", so its line had one field too
many: "Use%" came out as "/srv/nightly", failed to parse, and the line was
skipped like a pseudo filesystem. The disk filled up and backups failed for a
week without an alert.

The fix reads the mount table in /proc/mounts format, where spaces, tabs,
newlines and backslashes in paths are escaped as octal (\\040 etc.), decodes
those escapes, and asks the kernel for the numbers with ``os.statvfs`` instead
of parsing human-oriented output. Mounts that cannot be measured are reported,
never silently skipped.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from typing import Callable

ALERT_USED_PERCENT = 90
# Pseudo filesystems that have no disk behind them.
IGNORED_FILESYSTEM_TYPES = {"proc", "sysfs", "tmpfs", "devtmpfs", "cgroup2", "overlay"}
OCTAL_ESCAPE = re.compile(r"\\([0-7]{3})")

StatVfs = Callable[[str], os.statvfs_result]


@dataclass(frozen=True)
class DiskUsage:
    mount_point: str
    used_percent: int


def naive_parse_df(df_output: str) -> list[DiskUsage]:
    """Original check: whitespace split, last field = mount, one before = Use%."""
    usages = []
    for line in df_output.splitlines()[1:]:
        fields = line.split()
        try:
            used_percent = int(fields[-2].rstrip("%"))
        except ValueError:
            # Meant for pseudo filesystems that show "-" instead of a number.
            continue
        usages.append(DiskUsage(fields[-1], used_percent))
    return usages


def decode_mount_path(field: str) -> str:
    """Undo the kernel's octal escapes: "\\040" is a space, "\\134" a backslash."""
    return OCTAL_ESCAPE.sub(lambda match: chr(int(match.group(1), 8)), field)


def real_mount_points(mounts_text: str) -> list[str]:
    """Mount points from /proc/mounts text, minus pseudo filesystems.

    Each line is "device mount_point fs_type options dump pass"; fields never
    contain a raw space because the kernel escapes it, so splitting is safe here.
    """
    mount_points = []
    for line in mounts_text.splitlines():
        fields = line.split(" ")
        if len(fields) < 3 or fields[2] in IGNORED_FILESYSTEM_TYPES:
            continue
        mount_points.append(decode_mount_path(fields[1]))
    return mount_points


def used_percent(stats: os.statvfs_result) -> int:
    """Use% the way df computes it: used / (used + available to users), rounded up."""
    used_blocks = stats.f_blocks - stats.f_bfree
    usable_blocks = used_blocks + stats.f_bavail
    if usable_blocks == 0:
        return 0
    return math.ceil(100 * used_blocks / usable_blocks)


def check_disks(mounts_text: str, statvfs: StatVfs = os.statvfs
                ) -> tuple[list[DiskUsage], list[str]]:
    """Measure every real mount; return (usages, mounts that could not be measured)."""
    usages: list[DiskUsage] = []
    unmeasured: list[str] = []
    for mount_point in real_mount_points(mounts_text):
        try:
            stats = statvfs(mount_point)
        except OSError:
            # A hung NFS mount or a vanished path is exactly what should alert.
            unmeasured.append(mount_point)
            continue
        usages.append(DiskUsage(mount_point, used_percent(stats)))
    return usages, unmeasured


def disks_to_alert(usages: list[DiskUsage]) -> list[str]:
    """Mount points at or above the alert threshold."""
    return [usage.mount_point for usage in usages if usage.used_percent >= ALERT_USED_PERCENT]
