"""Check certificate hostnames the way TLS clients do, not like shell globs.

The certificate monitor checked expiry and, for each hostname we serve,
whether a name in the certificate matched it, using ``fnmatch``. In a shell
glob "*" matches anything, dots included, so ``*.shop.example`` "matched"
the new ``api.eu.shop.example`` endpoint. TLS clients follow RFC 6125: a
wildcard stands for exactly one whole label, so phones and browsers rejected
the certificate while the monitor stayed green.

The fix implements the client rules: compare case-insensitively without a
trailing dot, let "*" match only the entire left-most label, never let it match
the bare parent domain, refuse wildcards that cover a whole public suffix like
"*.com", and never use wildcards for IP addresses.
"""
from __future__ import annotations

import fnmatch
import ipaddress
from dataclasses import dataclass

WILDCARD_LABEL = "*"
# A wildcard needs at least this many labels after it ("*.shop.example" is fine,
# "*.example" would cover a whole top-level domain).
MIN_LABELS_AFTER_WILDCARD = 2


@dataclass(frozen=True)
class Certificate:
    """The parts of a certificate the monitor needs."""
    subject_alt_names: tuple[str, ...]
    days_until_expiry: int


def normalize(name: str) -> str:
    """DNS names are case-insensitive, and "host." is the same as "host"."""
    return name.strip().rstrip(".").lower()


def naive_name_matches(pattern: str, hostname: str) -> bool:
    """The original check: shell-glob matching, where "*" also matches dots."""
    return fnmatch.fnmatch(hostname.lower(), pattern.lower())


def is_ip_address(hostname: str) -> bool:
    """True for IPv4 or IPv6 literals, which TLS matches exactly, never by wildcard."""
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return True


def wildcard_matches(pattern_labels: list[str], host_labels: list[str]) -> bool:
    """Apply the RFC 6125 wildcard rules to already-split, normalized labels."""
    if pattern_labels[0] != WILDCARD_LABEL:
        # Partial wildcards like "api*.shop.example" are rejected by browsers.
        return False
    if len(pattern_labels) - 1 < MIN_LABELS_AFTER_WILDCARD:
        return False
    # "*" replaces exactly one label, so the label counts must be equal; this
    # also stops "*.shop.example" from matching "shop.example" itself.
    if len(host_labels) != len(pattern_labels):
        return False
    return host_labels[1:] == pattern_labels[1:] and host_labels[0] != ""


def name_matches(pattern: str, hostname: str) -> bool:
    """Does one certificate name cover this hostname, as a TLS client decides it?"""
    pattern = normalize(pattern)
    hostname = normalize(hostname)
    if pattern == hostname:
        return True
    if WILDCARD_LABEL not in pattern or is_ip_address(hostname):
        return False
    return wildcard_matches(pattern.split("."), hostname.split("."))


def certificate_covers(certificate: Certificate, hostname: str) -> bool:
    """True if any subject alternative name covers the hostname."""
    for name in certificate.subject_alt_names:
        if name_matches(name, hostname):
            return True
    return False


def uncovered_hostnames(certificate: Certificate, hostnames: list[str]) -> list[str]:
    """The hostnames this certificate is served for but does not actually cover."""
    missing = []
    for hostname in hostnames:
        if not certificate_covers(certificate, hostname):
            missing.append(hostname)
    return missing


def naive_uncovered_hostnames(certificate: Certificate, hostnames: list[str]) -> list[str]:
    """The original monitor's view, using glob matching."""
    missing = []
    for hostname in hostnames:
        if not any(naive_name_matches(name, hostname) for name in certificate.subject_alt_names):
            missing.append(hostname)
    return missing
