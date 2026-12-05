"""Certificate expiry monitor that checks every address behind a hostname.

The old monitor resolved ``shop.example.com`` once, connected to the first
address it got back and reported that certificate's days left. The name has
four A records (one per load-balancer node) plus an AAAA record. A node that
missed the last renewal kept serving a certificate with two days left, so
about one connection in four was about to fail while the monitor read 61
days, or 2, depending only on which record DNS happened to list first.

The fix resolves ALL addresses (IPv4 and IPv6), connects to each one with
the hostname as SNI, reports days left per endpoint, alerts on the worst
one, and treats an endpoint it cannot reach as a failure, not a skip.
"""
from __future__ import annotations

import socket
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

SECONDS_PER_DAY = 86_400
WARN_DAYS = 14          # page when any endpoint has fewer days left than this
HTTPS_PORT = 443


@dataclass(frozen=True)
class Certificate:
    """The parts of a served leaf certificate the monitor needs."""
    subject: str
    not_after: datetime


class Resolver(Protocol):
    def resolve(self, hostname: str) -> list[str]:
        """Every IPv4 and IPv6 address for ``hostname``, in DNS order."""


class CertFetcher(Protocol):
    def fetch(self, address: str, port: int, server_name: str) -> Certificate:
        """TLS-connect to ``address`` sending ``server_name`` as SNI.

        Raises OSError if the endpoint cannot be reached.
        """


@dataclass(frozen=True)
class EndpointResult:
    """Outcome of checking one address."""
    address: str
    days_left: int | None       # None when the endpoint could not be checked
    error: str | None = None


def days_until(not_after: datetime, now: datetime) -> int:
    """Whole days left before ``not_after`` (negative once expired)."""
    seconds_left = (not_after - now).total_seconds()
    return int(seconds_left // SECONDS_PER_DAY)


def naive_days_left(hostname: str, resolver: Resolver, fetcher: CertFetcher,
                    now: datetime) -> int:
    """Original monitor: check only the first address DNS returned."""
    first_address = resolver.resolve(hostname)[0]
    certificate = fetcher.fetch(first_address, HTTPS_PORT, hostname)
    return days_until(certificate.not_after, now)


def check_endpoint(address: str, hostname: str, fetcher: CertFetcher,
                   now: datetime) -> EndpointResult:
    """Days left on the certificate one address serves, or the error."""
    try:
        certificate = fetcher.fetch(address, HTTPS_PORT, hostname)
    except OSError as error:
        # An address users are sent to but we cannot check is a failure:
        # their connections fail too.
        return EndpointResult(address, None, f"{type(error).__name__}: {error}")
    return EndpointResult(address, days_until(certificate.not_after, now))


def check_all_endpoints(hostname: str, resolver: Resolver, fetcher: CertFetcher,
                        now: datetime) -> list[EndpointResult]:
    """Check every distinct address the hostname resolves to."""
    results: list[EndpointResult] = []
    seen: set[str] = set()
    for address in resolver.resolve(hostname):
        if address in seen:
            continue
        seen.add(address)
        results.append(check_endpoint(address, hostname, fetcher, now))
    return results


def worst_days_left(results: list[EndpointResult]) -> int | None:
    """Fewest days left among the endpoints that answered."""
    checked = [result.days_left for result in results if result.days_left is not None]
    if not checked:
        return None
    return min(checked)


def needs_alert(results: list[EndpointResult], warn_days: int = WARN_DAYS) -> bool:
    """Page if any endpoint is unreachable, close to expiry, or none exist."""
    if not results:
        return True
    for result in results:
        if result.days_left is None or result.days_left < warn_days:
            return True
    return False


def system_resolver_addresses(hostname: str, port: int = HTTPS_PORT) -> list[str]:
    """Real resolver: every IPv4 and IPv6 address getaddrinfo returns.

    ``socket.gethostbyname`` returns a single IPv4 address, which is how the
    original monitor ended up checking one node.
    """
    addresses: list[str] = []
    for family, _, _, _, sockaddr in socket.getaddrinfo(hostname, port,
                                                        type=socket.SOCK_STREAM):
        if family in (socket.AF_INET, socket.AF_INET6) and sockaddr[0] not in addresses:
            addresses.append(sockaddr[0])
    return addresses
