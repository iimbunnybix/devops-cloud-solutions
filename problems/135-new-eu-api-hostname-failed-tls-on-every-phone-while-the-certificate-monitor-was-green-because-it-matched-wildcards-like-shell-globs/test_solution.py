import unittest

from solution import (Certificate, certificate_covers, naive_uncovered_hostnames, name_matches,
                      uncovered_hostnames)

WILDCARD_CERT = Certificate(subject_alt_names=("*.shop.example",), days_until_expiry=60)
SERVED_HOSTNAMES = ["www.shop.example", "api.shop.example", "api.eu.shop.example"]


class ReproduceProblem(unittest.TestCase):
    def test_glob_monitor_reports_every_hostname_as_covered(self):
        self.assertEqual(naive_uncovered_hostnames(WILDCARD_CERT, SERVED_HOSTNAMES), [])


class FixWildcardRules(unittest.TestCase):
    def test_two_level_subdomain_is_reported_as_uncovered(self):
        self.assertEqual(uncovered_hostnames(WILDCARD_CERT, SERVED_HOSTNAMES),
                         ["api.eu.shop.example"])

    def test_wildcard_covers_one_label(self):
        self.assertTrue(name_matches("*.shop.example", "api.shop.example"))

    def test_wildcard_does_not_cover_the_parent_domain(self):
        self.assertFalse(name_matches("*.shop.example", "shop.example"))

    def test_wildcard_over_a_top_level_domain_is_refused(self):
        self.assertFalse(name_matches("*.example", "shop.example"))

    def test_partial_wildcard_label_is_refused(self):
        self.assertFalse(name_matches("api*.shop.example", "api1.shop.example"))

    def test_wildcard_only_counts_in_the_left_most_label(self):
        self.assertFalse(name_matches("api.*.example", "api.shop.example"))

    def test_ip_address_is_never_matched_by_a_wildcard(self):
        self.assertFalse(name_matches("*.0.0.10", "10.0.0.10"))
        self.assertTrue(name_matches("10.0.0.10", "10.0.0.10"))


class FixExactNames(unittest.TestCase):
    def test_comparison_ignores_case(self):
        self.assertTrue(name_matches("API.Shop.Example", "api.shop.example"))

    def test_trailing_dot_is_ignored(self):
        self.assertTrue(name_matches("*.shop.example", "api.shop.example."))

    def test_adding_the_regional_name_to_the_certificate_fixes_it(self):
        fixed = Certificate(("*.shop.example", "*.eu.shop.example"), days_until_expiry=90)
        self.assertEqual(uncovered_hostnames(fixed, SERVED_HOSTNAMES), [])

    def test_unrelated_domain_is_not_covered(self):
        self.assertFalse(certificate_covers(WILDCARD_CERT, "shop.example.attacker.test"))


if __name__ == "__main__":
    unittest.main()
