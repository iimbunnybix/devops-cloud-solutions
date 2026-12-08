"""Evaluate per-host saturation per host, not as a fleet average.

The upload service's disk alert averaged disk usage across all 20 hosts and
paged above 85%. One host's log directory filled its disk to 100% and that
host failed every upload routed to it (5% of all uploads), yet the fleet
average only moved from 55% to about 57%: one host is a twentieth of the
average. A full disk breaks the host that owns it, not "the fleet". This
module evaluates the threshold on every host and sends one grouped alert that
names the hosts in trouble.
"""
from __future__ import annotations

from dataclasses import dataclass

FLEET_AVERAGE_THRESHOLD_PCT = 85.0   # the original rule
HOST_THRESHOLD_PCT = 90.0            # page when any single host passes this
DISK_FULL_PCT = 100.0


@dataclass(frozen=True)
class DiskAlert:
    """One notification for the whole fleet, listing every host over the line."""
    hosts: tuple[str, ...]
    worst_host: str
    worst_usage_pct: float


def fleet_average(usage_by_host: dict[str, float]) -> float:
    """Mean disk usage across hosts (what the original dashboard showed)."""
    if not usage_by_host:
        return 0.0
    return sum(usage_by_host.values()) / len(usage_by_host)


def naive_fleet_average_alert(usage_by_host: dict[str, float]) -> bool:
    """Original rule: page when the AVERAGE host is nearly full."""
    return fleet_average(usage_by_host) > FLEET_AVERAGE_THRESHOLD_PCT


def hosts_over_threshold(usage_by_host: dict[str, float],
                         threshold_pct: float = HOST_THRESHOLD_PCT) -> list[str]:
    """Names of hosts whose own disk usage is above the threshold, sorted."""
    over = []
    for host, usage in usage_by_host.items():
        if usage > threshold_pct:
            over.append(host)
    over.sort()
    return over


def per_host_disk_alert(usage_by_host: dict[str, float]) -> DiskAlert | None:
    """Fixed rule: check each host, and group all offenders into one alert.

    WHY one alert: if a bad config fills every disk at once, on-call should get
    one page listing 20 hosts, not 20 pages.
    """
    offenders = hosts_over_threshold(usage_by_host)
    if not offenders:
        return None
    worst_host = offenders[0]
    for host in offenders:
        if usage_by_host[host] > usage_by_host[worst_host]:
            worst_host = host
    return DiskAlert(tuple(offenders), worst_host, usage_by_host[worst_host])


def failing_upload_share(usage_by_host: dict[str, float]) -> float:
    """Share of uploads that fail, with uploads spread evenly over hosts.

    A host with a full disk cannot write the uploaded file, so every upload
    routed to it fails.
    """
    if not usage_by_host:
        return 0.0
    full_hosts = 0
    for usage in usage_by_host.values():
        if usage >= DISK_FULL_PCT:
            full_hosts += 1
    return full_hosts / len(usage_by_host)
