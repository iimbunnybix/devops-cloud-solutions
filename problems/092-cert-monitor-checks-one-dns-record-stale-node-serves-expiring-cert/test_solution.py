import unittest
from datetime import datetime, timedelta, timezone

from solution import (HTTPS_PORT, WARN_DAYS, Certificate, EndpointResult,
                      check_all_endpoints, days_until, naive_days_left, needs_alert,
                      system_resolver_addresses, worst_days_left)

HOSTNAME = "shop.example.com"
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
RENEWED_NODES = ["203.0.113.11", "203.0.113.12", "203.0.113.13"]
STALE_NODE = "203.0.113.14"
IPV6_NODE = "2001:db8::14"
RENEWED_CERT = Certificate(HOSTNAME, NOW + timedelta(days=61, hours=5))
STALE_CERT = Certificate(HOSTNAME, NOW + timedelta(days=2, hours=3))
DEFAULT_CERT = Certificate("default.lb.internal", NOW + timedelta(days=300))


class RoundRobinResolver:
    """DNS that rotates the order of its A records on every query."""

    def __init__(self, ipv4: list[str], ipv6: list[str]) -> None:
        self.ipv4 = list(ipv4)
        self.ipv6 = list(ipv6)
        self.queries = 0

    def resolve(self, hostname: str) -> list[str]:
        offset = self.queries % len(self.ipv4)
        self.queries += 1
        rotated = self.ipv4[offset:] + self.ipv4[:offset]
        return rotated + self.ipv6


class FakeFetcher:
    """Serves a certificate per address; unknown SNI gets the default cert."""

    def __init__(self, certs: dict[str, Certificate], unreachable: set[str]) -> None:
        self.certs = certs
        self.unreachable = unreachable
        self.connections: list[tuple[str, int, str]] = []

    def fetch(self, address: str, port: int, server_name: str) -> Certificate:
        self.connections.append((address, port, server_name))
        if address in self.unreachable:
            raise ConnectionRefusedError(f"{address}:{port} refused")
        if server_name != HOSTNAME:
            return DEFAULT_CERT
        return self.certs[address]


def production_setup() -> tuple[RoundRobinResolver, FakeFetcher]:
    """Four IPv4 load-balancer nodes (one stale) and an IPv6 address that refuses."""
    certs = {address: RENEWED_CERT for address in RENEWED_NODES}
    certs[STALE_NODE] = STALE_CERT
    resolver = RoundRobinResolver(RENEWED_NODES + [STALE_NODE], [IPV6_NODE])
    fetcher = FakeFetcher(certs, unreachable={IPV6_NODE})
    return resolver, fetcher


class ReproduceProblem(unittest.TestCase):
    def test_naive_monitor_reports_61_days_on_the_first_check(self):
        resolver, fetcher = production_setup()
        self.assertEqual(naive_days_left(HOSTNAME, resolver, fetcher, NOW), 61)

    def test_naive_result_depends_on_which_record_dns_lists_first(self):
        resolver, fetcher = production_setup()
        readings = [naive_days_left(HOSTNAME, resolver, fetcher, NOW) for _ in range(4)]
        self.assertEqual(readings, [61, 61, 61, 2])

    def test_naive_monitor_never_looks_at_the_ipv6_address(self):
        resolver, fetcher = production_setup()
        for _ in range(4):
            naive_days_left(HOSTNAME, resolver, fetcher, NOW)
        checked = {address for address, _, _ in fetcher.connections}
        self.assertNotIn(IPV6_NODE, checked)


class FixCheckEveryEndpoint(unittest.TestCase):
    def setUp(self):
        resolver, self.fetcher = production_setup()
        self.results = check_all_endpoints(HOSTNAME, resolver, self.fetcher, NOW)

    def test_every_address_is_checked_once(self):
        addresses = [result.address for result in self.results]
        self.assertEqual(addresses, RENEWED_NODES + [STALE_NODE, IPV6_NODE])

    def test_worst_endpoint_has_two_days_left(self):
        self.assertEqual(worst_days_left(self.results), 2)

    def test_stale_node_triggers_an_alert(self):
        self.assertTrue(needs_alert(self.results))

    def test_unreachable_endpoint_is_reported_with_its_error(self):
        ipv6_result = self.results[-1]
        self.assertIsNone(ipv6_result.days_left)
        self.assertIn("ConnectionRefusedError", ipv6_result.error)

    def test_every_connection_sends_the_hostname_as_sni(self):
        for address, port, server_name in self.fetcher.connections:
            self.assertEqual((port, server_name), (HTTPS_PORT, HOSTNAME), address)


class AlertRules(unittest.TestCase):
    def test_all_endpoints_healthy_does_not_alert(self):
        results = [EndpointResult(address, 61) for address in RENEWED_NODES]
        self.assertFalse(needs_alert(results))

    def test_unreachable_endpoint_alone_alerts(self):
        results = [EndpointResult("203.0.113.11", 61),
                   EndpointResult(IPV6_NODE, None, "timeout")]
        self.assertTrue(needs_alert(results))

    def test_exactly_warn_days_left_does_not_alert(self):
        self.assertFalse(needs_alert([EndpointResult("203.0.113.11", WARN_DAYS)]))

    def test_one_day_under_warn_days_alerts(self):
        self.assertTrue(needs_alert([EndpointResult("203.0.113.11", WARN_DAYS - 1)]))

    def test_hostname_with_no_addresses_alerts(self):
        self.assertTrue(needs_alert([]))

    def test_worst_days_left_is_none_when_nothing_answered(self):
        self.assertIsNone(worst_days_left([EndpointResult(IPV6_NODE, None, "timeout")]))


class EdgeCases(unittest.TestCase):
    def test_expired_certificate_has_negative_days_left(self):
        self.assertEqual(days_until(NOW - timedelta(hours=1), NOW), -1)

    def test_duplicate_dns_records_are_checked_once(self):
        resolver = RoundRobinResolver(["203.0.113.11", "203.0.113.11"], [])
        fetcher = FakeFetcher({"203.0.113.11": RENEWED_CERT}, unreachable=set())
        results = check_all_endpoints(HOSTNAME, resolver, fetcher, NOW)
        self.assertEqual(len(results), 1)

    def test_system_resolver_finds_localhost_without_network(self):
        self.assertTrue(system_resolver_addresses("localhost"))


if __name__ == "__main__":
    unittest.main()
