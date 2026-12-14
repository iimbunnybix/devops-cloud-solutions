"""Spread load onto new pods when clients hold long-lived HTTP/2 connections.

Callers keep one HTTP/2 (or gRPC) connection open and send every request over
it. The load balancer only picks a pod when a connection is OPENED, so after
scaling from 3 to 9 pods the existing connections stayed on the 3 old pods
and the 6 new pods received nothing. The fix gives every connection a maximum
age (like gRPC's MAX_CONNECTION_AGE), with random jitter so all connections
do not reconnect in the same second; each reconnect is balanced across the
pods that exist at that moment.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

MAX_CONNECTION_AGE_SECONDS = 300.0
# Up to +10% extra age, so connections opened together do not close together.
AGE_JITTER_FRACTION = 0.10


@dataclass
class Connection:
    """One long-lived client connection, pinned to the pod chosen when it opened."""

    client_id: int
    pod: str
    opened_at: float
    max_age: float | None = None   # None: never recycled (the original setup)


class RoundRobinBalancer:
    """Picks pods in turn from the CURRENT pod list, like a connection-level LB."""

    def __init__(self, pods: list[str]) -> None:
        self.pods = list(pods)
        self.next_index = 0

    def set_pods(self, pods: list[str]) -> None:
        """Replace the pod list after a scale event."""
        self.pods = list(pods)
        self.next_index = 0

    def pick(self) -> str:
        """Return the next pod in rotation."""
        pod = self.pods[self.next_index % len(self.pods)]
        self.next_index += 1
        return pod


def jittered_max_age(rng: random.Random, base_age: float = MAX_CONNECTION_AGE_SECONDS,
                     jitter_fraction: float = AGE_JITTER_FRACTION) -> float:
    """Base age plus a random extra of up to `jitter_fraction` of it."""
    return base_age * (1.0 + rng.uniform(0.0, jitter_fraction))


def naive_open_connections(client_count: int, balancer: RoundRobinBalancer,
                           now: float) -> list[Connection]:
    """Original clients: open one connection each and keep it forever."""
    connections = []
    for client_id in range(client_count):
        connections.append(Connection(client_id, balancer.pick(), now))
    return connections


def open_connections(client_count: int, balancer: RoundRobinBalancer, now: float,
                     rng: random.Random) -> list[Connection]:
    """Fixed clients: every connection gets its own jittered maximum age."""
    connections = []
    for client_id in range(client_count):
        connections.append(Connection(client_id, balancer.pick(), now, jittered_max_age(rng)))
    return connections


def recycle_expired(connections: list[Connection], balancer: RoundRobinBalancer,
                    now: float, rng: random.Random) -> int:
    """Reconnect every connection older than its max age; return how many did.

    The server sends GOAWAY and the client reopens; the new connection goes
    through the balancer again, so it can land on a pod added since.
    """
    reconnected = 0
    for connection in connections:
        if connection.max_age is None:
            continue
        if now - connection.opened_at < connection.max_age:
            continue
        connection.pod = balancer.pick()
        connection.opened_at = now
        connection.max_age = jittered_max_age(rng)
        reconnected += 1
    return reconnected


def connections_per_pod(connections: list[Connection], pods: list[str]) -> dict[str, int]:
    """How many connections (and so what share of requests) each pod carries."""
    counts = {pod: 0 for pod in pods}
    for connection in connections:
        counts[connection.pod] = counts.get(connection.pod, 0) + 1
    return counts
