"""Request-rate graphs showed spikes of thousands of requests a second that never happened.

Prometheus scraped the checkout service through its load balancer address, so
each scrape landed on a different instance. Every instance has its own
``requests_total`` counter, started at a different time, so the single series
jumped between unrelated values. ``rate()`` treats any drop in a counter as a
process restart and counts the whole new value as fresh requests, so each
switch to a younger instance looked like a burst of hundreds of thousands.

The fix scrapes every instance as its own target (service discovery), computes
the increase per instance, and sums afterwards.
"""
from __future__ import annotations

from dataclasses import dataclass

SCRAPE_INTERVAL_SECONDS = 15


@dataclass
class Instance:
    """One service instance and its monotonically increasing request counter."""

    name: str
    requests_total: int
    requests_per_second: int

    def advance(self, seconds: int) -> None:
        self.requests_total += self.requests_per_second * seconds


def counter_increase(values: list[int]) -> int:
    """Increase of one counter series, the way Prometheus increase() handles resets.

    A value lower than the previous one means the process restarted from zero,
    so the new value itself is all new requests.
    """
    total = 0
    for previous, current in zip(values, values[1:]):
        if current >= previous:
            total += current - previous
        else:
            total += current
    return total


def naive_scrape_through_load_balancer(instances: list[Instance], scrapes: int) -> list[int]:
    """Original setup: one target, the load balancer, which picks the next instance."""
    series = []
    for scrape_index in range(scrapes):
        # Round-robin stands in for the load balancer's choice of backend.
        chosen = instances[scrape_index % len(instances)]
        series.append(chosen.requests_total)
        for instance in instances:
            instance.advance(SCRAPE_INTERVAL_SECONDS)
    return series


def scrape_each_instance(instances: list[Instance], scrapes: int) -> dict[str, list[int]]:
    """Fixed setup: every instance is its own target with its own series."""
    series: dict[str, list[int]] = {instance.name: [] for instance in instances}
    for _ in range(scrapes):
        for instance in instances:
            series[instance.name].append(instance.requests_total)
        for instance in instances:
            instance.advance(SCRAPE_INTERVAL_SECONDS)
    return series


def total_rate_per_second(series_by_instance: dict[str, list[int]]) -> float:
    """Sum the per-instance increases first, then divide by the time covered.

    Summing raw counters across instances before rate() would break the same
    way when one instance restarts, so the sum comes after the increase.
    """
    total_increase = 0
    seconds_covered = 0
    for values in series_by_instance.values():
        total_increase += counter_increase(values)
        seconds_covered = (len(values) - 1) * SCRAPE_INTERVAL_SECONDS
    return total_increase / seconds_covered


def naive_rate_per_second(series: list[int]) -> float:
    """rate() over the single load-balanced series."""
    return counter_increase(series) / ((len(series) - 1) * SCRAPE_INTERVAL_SECONDS)


def checkout_fleet() -> list[Instance]:
    """Three instances at 10 requests/s each, started days apart."""
    return [
        Instance("checkout-a", 2_000_000, 10),
        Instance("checkout-b", 500_000, 10),
        Instance("checkout-c", 1_000, 10),
    ]
