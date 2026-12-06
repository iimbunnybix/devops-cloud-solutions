"""Plan region capacity for the day a region fails, not for an ordinary peak.

Each region was sized so its own peak stayed under a 75% utilization alert,
and every dashboard was green. But when a region fails, latency-based routing
sends all of its users to the *nearest* surviving region, which then has to
carry two regions' peak. That region overloads, fails its health checks, and
its traffic moves on again: one regional outage became a global one.

``capacity_plan`` checks every single-region failure with the real failover
order, finds the worst load each region would have to absorb, and says how
many instances each region needs to stay under a target utilization even then.
``simulate_cascade`` shows what happens when a region is lost.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# The old check: alert when a region's own peak passes 75% of its capacity.
UTILIZATION_ALERT = 0.75
# After absorbing a failed region, stay under 85%: headroom for spikes and
# for the latency rise that comes with very high utilization.
FAILOVER_TARGET_UTILIZATION = 0.85


@dataclass(frozen=True)
class Region:
    """One region's fleet and its own peak traffic in requests per second."""

    name: str
    instances: int
    rps_per_instance: int
    peak_rps: int

    @property
    def capacity_rps(self) -> int:
        return self.instances * self.rps_per_instance


@dataclass(frozen=True)
class RegionPlan:
    """Instances a region needs to survive the worst single-region failure."""

    name: str
    worst_case_rps: int
    worst_case_lost_region: str | None
    current_instances: int
    required_instances: int

    @property
    def extra_instances(self) -> int:
        return max(0, self.required_instances - self.current_instances)


def naive_capacity_ok(regions: list[Region]) -> bool:
    """The original check: every region's own peak is under the alert line."""
    for region in regions:
        if region.peak_rps > region.capacity_rps * UTILIZATION_ALERT:
            return False
    return True


def route_traffic(regions: list[Region], failover_order: dict[str, list[str]],
                  down: set[str]) -> tuple[dict[str, int], int]:
    """Where each region's users end up when the regions in ``down`` are gone.

    Users of a healthy region stay there. Users of a down region go to the
    first healthy region in its failover list, the way latency or geo DNS
    routing does: all of it to the nearest survivor, not spread evenly.
    Returns (load per healthy region, requests per second nobody can serve).
    """
    load = {region.name: 0 for region in regions if region.name not in down}
    unserved_rps = 0
    for region in regions:
        target = pick_target(region.name, failover_order, down)
        if target is None:
            unserved_rps += region.peak_rps
        else:
            load[target] += region.peak_rps
    return load, unserved_rps


def pick_target(origin: str, failover_order: dict[str, list[str]],
                down: set[str]) -> str | None:
    """The region that serves ``origin``'s users: itself, else its first healthy backup."""
    if origin not in down:
        return origin
    for backup in failover_order.get(origin, []):
        if backup not in down:
            return backup
    return None


def simulate_cascade(regions: list[Region], failover_order: dict[str, list[str]],
                     first_lost: str) -> set[str]:
    """Lose one region, then keep failing any region pushed past 100% capacity.

    An overloaded region times out on its health checks and is taken out of
    DNS too, so its traffic moves on. Returns every region that ends up down.
    """
    capacity = {region.name: region.capacity_rps for region in regions}
    down = {first_lost}
    while True:
        load, _ = route_traffic(regions, failover_order, down)
        overloaded = {name for name, rps in load.items() if rps > capacity[name]}
        if not overloaded:
            return down
        down |= overloaded


def worst_case_load(regions: list[Region], failover_order: dict[str, list[str]],
                    region_name: str) -> tuple[int, str | None]:
    """Highest load a region carries across 'nothing lost' and every single-region loss."""
    normal_load, _ = route_traffic(regions, failover_order, set())
    worst_rps, worst_lost = normal_load[region_name], None
    for lost in regions:
        if lost.name == region_name:
            continue
        load, _ = route_traffic(regions, failover_order, {lost.name})
        if load[region_name] > worst_rps:
            worst_rps, worst_lost = load[region_name], lost.name
    return worst_rps, worst_lost


def capacity_plan(regions: list[Region],
                  failover_order: dict[str, list[str]]) -> list[RegionPlan]:
    """Instances each region needs to stay under the target after any one region fails."""
    plans: list[RegionPlan] = []
    for region in regions:
        worst_rps, worst_lost = worst_case_load(regions, failover_order, region.name)
        needed_rps = worst_rps / FAILOVER_TARGET_UTILIZATION
        # WHY: round up; a fraction of an instance cannot be bought, and
        # rounding down would leave the region just over the target.
        required = math.ceil(needed_rps / region.rps_per_instance)
        # WHY: never plan below today's fleet; shrinking is a separate decision.
        required = max(required, region.instances)
        plans.append(RegionPlan(region.name, worst_rps, worst_lost,
                                region.instances, required))
    return plans


def apply_plan(regions: list[Region], plans: list[RegionPlan]) -> list[Region]:
    """Regions resized to the planned instance counts."""
    required = {plan.name: plan.required_instances for plan in plans}
    resized: list[Region] = []
    for region in regions:
        resized.append(Region(region.name, required[region.name],
                              region.rps_per_instance, region.peak_rps))
    return resized
