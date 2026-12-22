"""Deploy a renewed certificate only once slow-clocked clients consider it valid.

The internal CA issued certificates with notBefore set to the exact second of
issuance, and the renewal job deployed them straight away. Card terminals
whose clocks ran a few minutes slow saw a certificate that was "not yet
valid" and refused every connection until their clocks caught up. This module
issues certificates backdated by a few minutes and adds a deploy gate: a new
certificate goes live only when even a client whose clock is
MAX_CLIENT_CLOCK_SKEW_SECONDS slow would accept it, and only if it still has
enough life left.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

# Terminals sync time daily; measured drift stays within 10 minutes.
MAX_CLIENT_CLOCK_SKEW_SECONDS = 10 * 60
# Backdate notBefore by more than the skew, so the gate rarely has to wait.
BACKDATE_SECONDS = 60 * 60
CERT_LIFETIME_SECONDS = 90 * 24 * 60 * 60
# Do not deploy a certificate that would expire before the next renewal run.
MIN_REMAINING_SECONDS = 7 * 24 * 60 * 60


@dataclass(frozen=True)
class Certificate:
    serial: str
    not_before: float
    not_after: float


def naive_issue(serial: str, now: float) -> Certificate:
    """Original CA: valid from the exact second of issuance."""
    return Certificate(serial, now, now + CERT_LIFETIME_SECONDS)


def naive_ready_to_deploy(certificate: Certificate, now: float) -> bool:
    """Original gate: valid according to the server's own clock."""
    return certificate.not_before <= now < certificate.not_after


def client_accepts(certificate: Certificate, client_clock: float) -> bool:
    """What a TLS client checks: its own clock must be inside the validity window."""
    return certificate.not_before <= client_clock < certificate.not_after


def issue(serial: str, now: float) -> Certificate:
    """Fixed CA: backdated notBefore, same total lifetime from issuance."""
    return Certificate(serial, now - BACKDATE_SECONDS, now + CERT_LIFETIME_SECONDS)


def earliest_safe_deploy_time(certificate: Certificate) -> float:
    """When a client whose clock is the maximum skew slow first accepts the certificate."""
    return certificate.not_before + MAX_CLIENT_CLOCK_SKEW_SECONDS


def ready_to_deploy(certificate: Certificate, now: float) -> bool:
    """True when slow and fast clients both accept it and it has enough life left."""
    if now < earliest_safe_deploy_time(certificate):
        return False
    # A client whose clock is fast reaches notAfter early, so leave a margin there too.
    remaining = certificate.not_after - MAX_CLIENT_CLOCK_SKEW_SECONDS - now
    return remaining >= MIN_REMAINING_SECONDS


def simulated_clock_offsets(terminal_count: int, seed: int) -> list[float]:
    """Clock offsets of a terminal fleet, mostly slow, up to the measured maximum."""
    generator = random.Random(seed)
    offsets = []
    for _ in range(terminal_count):
        offsets.append(generator.uniform(-MAX_CLIENT_CLOCK_SKEW_SECONDS, 120.0))
    return offsets


def count_rejecting_clients(certificate: Certificate, deploy_time: float,
                            clock_offsets: list[float]) -> int:
    """How many clients refuse the certificate at the moment it is deployed."""
    rejecting = 0
    for offset in clock_offsets:
        if not client_accepts(certificate, deploy_time + offset):
            rejecting += 1
    return rejecting
