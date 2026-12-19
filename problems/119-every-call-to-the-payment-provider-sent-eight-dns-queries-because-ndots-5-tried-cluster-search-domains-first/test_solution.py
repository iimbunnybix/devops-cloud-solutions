import unittest

from solution import (FakeDnsServer, candidate_names, fixed_config, lookup_latency_ms,
                      original_config, queries_for, resolve)

PROVIDER = "api.payments.example.com"
IN_CLUSTER_SERVICE = "orders.shop.svc.cluster.local"
KNOWN = {PROVIDER, IN_CLUSTER_SERVICE}


class ReproduceProblem(unittest.TestCase):
    def test_external_name_sends_eight_queries(self):
        self.assertEqual(queries_for(PROVIDER, original_config(), KNOWN), 8)

    def test_search_domains_are_tried_before_the_real_name(self):
        self.assertEqual(candidate_names(PROVIDER, original_config()), [
            "api.payments.example.com.shop.svc.cluster.local",
            "api.payments.example.com.svc.cluster.local",
            "api.payments.example.com.cluster.local",
            "api.payments.example.com",
        ])

    def test_three_of_four_round_trips_are_wasted(self):
        self.assertEqual(lookup_latency_ms(PROVIDER, original_config(), KNOWN), 8)


class FixTrailingDot(unittest.TestCase):
    def test_absolute_name_sends_only_two_queries(self):
        self.assertEqual(queries_for(PROVIDER + ".", original_config(), KNOWN), 2)

    def test_absolute_name_resolves_to_the_same_host(self):
        server = FakeDnsServer(set(KNOWN))
        self.assertEqual(resolve(PROVIDER + ".", original_config(), server), PROVIDER)


class FixLowerNdots(unittest.TestCase):
    def test_external_name_with_three_dots_is_tried_as_is_first(self):
        self.assertEqual(queries_for(PROVIDER, fixed_config(), KNOWN), 2)

    def test_short_service_name_still_resolves_through_search(self):
        server = FakeDnsServer(set(KNOWN))
        self.assertEqual(resolve("orders", fixed_config(), server), IN_CLUSTER_SERVICE)
        self.assertEqual(len(server.queries), 2)

    def test_namespace_qualified_name_still_resolves(self):
        server = FakeDnsServer(set(KNOWN))
        self.assertEqual(resolve("orders.shop", fixed_config(), server), IN_CLUSTER_SERVICE)

    def test_two_label_external_name_still_pays_for_search(self):
        # example.com has one dot, below ndots 2: the cost of not using a trailing dot.
        self.assertEqual(queries_for("example.com", fixed_config(), {"example.com"}), 8)

    def test_unknown_name_tries_every_candidate_and_returns_none(self):
        server = FakeDnsServer(set(KNOWN))
        self.assertIsNone(resolve("missing.example.org", fixed_config(), server))
        self.assertEqual(len(server.queries), 8)


if __name__ == "__main__":
    unittest.main()
