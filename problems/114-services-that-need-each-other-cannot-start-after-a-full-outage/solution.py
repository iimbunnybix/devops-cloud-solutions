"""Find services that can never start together after a full outage.

A platform had grown a circle of dependencies: the config service needed DNS,
DNS needed the login service, and the login service needed the config service.
Normal restarts worked, because the other two were always running. After a
power cut nothing was running, each service waited for another one, and none
started. This module finds such circles before a release, and calculates the
order in which services can start from zero.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter


@dataclass(frozen=True)
class Service:
    name: str
    needs: frozenset[str] = frozenset()
    # Dependencies for which a copy saved on local disk is enough to start.
    starts_from_saved_copy: frozenset[str] = field(default=frozenset())

    def needs_running(self) -> frozenset[str]:
        """Services that must really be up before this one can start."""
        return self.needs - self.starts_from_saved_copy


class UnknownDependency(Exception):
    """A service needs something that is not in the list, for example a typing error."""


class StartupCycle(Exception):
    """Some services wait for each other in a circle."""


def start_round(services: list[Service], running: set[str]) -> set[str]:
    """Names of the stopped services whose dependencies are all running."""
    ready = set()
    for service in services:
        if service.name not in running and service.needs_running() <= running:
            ready.add(service.name)
    return ready


def simulate_start(services: list[Service], already_running: set[str]) -> set[str]:
    """Start services round by round until nothing more can start; return what is up."""
    running = set(already_running)
    while True:
        ready = start_round(services, running)
        if not ready:
            return running
        running |= ready


def naive_release_check(services: list[Service]) -> bool:
    """Original check: restart each service alone while all the others are running."""
    all_names = {service.name for service in services}
    for service in services:
        others = all_names - {service.name}
        if simulate_start(services, others) != all_names:
            return False
    return True


def check_dependencies_exist(services: list[Service]) -> None:
    """A wrong name would otherwise look like a service that never comes up."""
    all_names = {service.name for service in services}
    for service in services:
        unknown = service.needs - all_names
        if unknown:
            raise UnknownDependency(f"{service.name} needs unknown {sorted(unknown)}")


def cold_start_plan(services: list[Service]) -> list[list[str]]:
    """Fixed check: return the waves in which everything starts from zero.

    Services in one wave can start at the same time. Raises StartupCycle and
    names the circle if no such order exists.
    """
    check_dependencies_exist(services)
    sorter: TopologicalSorter[str] = TopologicalSorter()
    for service in services:
        sorter.add(service.name, *service.needs_running())
    try:
        sorter.prepare()
    except CycleError as error:
        # graphlib lists the circle from dependency to dependent. Reverse it,
        # so that the arrow in the message can be read as "needs".
        circle = list(reversed(error.args[1]))
        raise StartupCycle(" -> ".join(circle)) from error
    waves = []
    while sorter.is_active():
        wave = sorted(sorter.get_ready())
        waves.append(wave)
        sorter.done(*wave)
    return waves
