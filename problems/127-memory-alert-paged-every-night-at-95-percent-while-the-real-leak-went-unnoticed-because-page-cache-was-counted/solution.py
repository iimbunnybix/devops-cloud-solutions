"""Memory alert counted reclaimable page cache, so it paged nightly and hid a real leak.

The container memory alert fired when ``memory.current / memory.max`` passed
90%. ``memory.current`` includes the page cache: file data the kernel keeps
in RAM after reads and drops as soon as a process needs the memory. A nightly
job that read large files pushed that ratio to 95% every night, the alert was
silenced, and a slow leak of real (anonymous) memory later OOM-killed the
service without a page.

The fix alerts on the working set, ``memory.current - inactive_file`` (the
definition the kubelet and cAdvisor use), sustained over several samples.
"""
from __future__ import annotations

from dataclasses import dataclass

ALERT_RATIO = 0.90
# The ratio must stay high this many consecutive samples (one per minute).
SUSTAINED_SAMPLES = 5
MIB = 1024 * 1024


@dataclass(frozen=True)
class MemorySample:
    """One reading of a container's cgroup v2 memory files."""

    minute: int
    current_bytes: int        # memory.current: everything charged, cache included
    inactive_file_bytes: int  # memory.stat inactive_file: cache the kernel drops first
    max_bytes: int            # memory.max: the container's limit


def naive_usage_ratio(sample: MemorySample) -> float:
    """Original metric: total charged memory over the limit."""
    return sample.current_bytes / sample.max_bytes


def working_set_bytes(sample: MemorySample) -> int:
    """Memory that cannot be freed cheaply; never below zero."""
    return max(0, sample.current_bytes - sample.inactive_file_bytes)


def working_set_ratio(sample: MemorySample) -> float:
    return working_set_bytes(sample) / sample.max_bytes


def naive_alert_minutes(samples: list[MemorySample]) -> list[int]:
    """Original rule: page on every sample whose total usage passes the threshold."""
    minutes = []
    for sample in samples:
        if naive_usage_ratio(sample) >= ALERT_RATIO:
            minutes.append(sample.minute)
    return minutes


def alert_start_minutes(samples: list[MemorySample]) -> list[int]:
    """Fixed rule: page once when the working set stays high for SUSTAINED_SAMPLES.

    Returns the minute each alert starts; a new alert can start only after the
    ratio has dropped below the threshold again.
    """
    starts = []
    high_streak = 0
    for sample in samples:
        if working_set_ratio(sample) >= ALERT_RATIO:
            high_streak += 1
        else:
            high_streak = 0
        # Fire exactly when the streak reaches the required length, not on
        # every later sample, so one incident is one page.
        if high_streak == SUSTAINED_SAMPLES:
            starts.append(sample.minute)
    return starts


def first_minute_out_of_memory(samples: list[MemorySample]) -> int | None:
    """First minute the memory that cannot be reclaimed fills the limit: the OOM kill."""
    for sample in samples:
        if working_set_bytes(sample) >= sample.max_bytes:
            return sample.minute
    return None


def nightly_batch_night(limit_mib: int = 1024) -> list[MemorySample]:
    """A healthy service (300 MiB of real memory) while a job fills the page cache."""
    samples = []
    for minute in range(60):
        cache_mib = min(680, minute * 40)
        samples.append(MemorySample(minute, (300 + cache_mib) * MIB, cache_mib * MIB, limit_mib * MIB))
    return samples


def slow_leak(limit_mib: int = 1024) -> list[MemorySample]:
    """Real memory grows 4 MiB a minute while little cache is held."""
    samples = []
    for minute in range(200):
        anonymous_mib = 300 + minute * 4
        samples.append(MemorySample(minute, (anonymous_mib + 20) * MIB, 20 * MIB, limit_mib * MIB))
    return samples
