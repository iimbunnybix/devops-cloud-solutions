"""Show why ndots:5 turns one external lookup into eight DNS queries, and fix it.

Kubernetes pods get a resolv.conf with three search domains and `ndots:5`. A
name with fewer than 5 dots, such as api.payments.example.com (3 dots), is
first tried with every search domain appended, and each of those fails with
NXDOMAIN before the real name is asked for. glibc asks for A and AAAA records
each time, so one lookup costs 8 queries, and the cluster DNS was overloaded
on every traffic peak. This module simulates the resolver's search rules and
shows two fixes: absolute names with a trailing dot, and a lower ndots.
"""
from __future__ import annotations

from dataclasses import dataclass, field

KUBERNETES_SEARCH_DOMAINS = ("shop.svc.cluster.local", "svc.cluster.local", "cluster.local")
KUBERNETES_DEFAULT_NDOTS = 5
FIXED_NDOTS = 2
# glibc's resolver sends an A and an AAAA query for every candidate name.
RECORD_TYPES = ("A", "AAAA")
ROUND_TRIP_MS = 2


@dataclass(frozen=True)
class ResolverConfig:
    """The parts of /etc/resolv.conf that decide which names are tried."""
    search_domains: tuple[str, ...]
    ndots: int


@dataclass
class FakeDnsServer:
    """Answers only for names it knows and counts every query it receives."""
    known_names: set[str]
    queries: list[tuple[str, str]] = field(default_factory=list)

    def query(self, name: str, record_type: str) -> bool:
        """Return True if the name exists (an answer), False for NXDOMAIN."""
        self.queries.append((name, record_type))
        return name in self.known_names


def candidate_names(name: str, config: ResolverConfig) -> list[str]:
    """The names the resolver will try, in order (the resolv.conf search rules).

    A trailing dot means "this is already complete": no search domains.
    With at least `ndots` dots the name is tried as-is first; with fewer,
    every search domain is tried first and the bare name last.
    """
    if name.endswith("."):
        return [name.rstrip(".")]
    with_search = [f"{name}.{domain}" for domain in config.search_domains]
    if name.count(".") >= config.ndots:
        return [name] + with_search
    return with_search + [name]


def resolve(name: str, config: ResolverConfig, server: FakeDnsServer) -> str | None:
    """Try candidates in order until one exists; return it, or None if none do."""
    for candidate in candidate_names(name, config):
        found = False
        for record_type in RECORD_TYPES:
            if server.query(candidate, record_type):
                found = True
        if found:
            return candidate
    return None


def queries_for(name: str, config: ResolverConfig, known_names: set[str]) -> int:
    """How many DNS queries one lookup of `name` sends."""
    server = FakeDnsServer(set(known_names))
    resolve(name, config, server)
    return len(server.queries)


def lookup_latency_ms(name: str, config: ResolverConfig, known_names: set[str]) -> int:
    """Latency of one lookup: A and AAAA go in parallel, candidates one after another."""
    server = FakeDnsServer(set(known_names))
    resolve(name, config, server)
    candidates_tried = len(server.queries) // len(RECORD_TYPES)
    return candidates_tried * ROUND_TRIP_MS


def original_config() -> ResolverConfig:
    """What every pod got by default."""
    return ResolverConfig(KUBERNETES_SEARCH_DOMAINS, KUBERNETES_DEFAULT_NDOTS)


def fixed_config() -> ResolverConfig:
    """Pod dnsConfig with a lower ndots: names with 2+ dots are tried as-is first.

    Short in-cluster names ("orders", "orders.shop") have fewer dots and so
    still go through the search list, which is what makes them work.
    """
    return ResolverConfig(KUBERNETES_SEARCH_DOMAINS, FIXED_NDOTS)
