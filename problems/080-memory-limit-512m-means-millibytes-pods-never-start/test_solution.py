import unittest
from decimal import Decimal

from solution import (MIB, InvalidQuantity, lint_container_memory, memory_limit_bytes,
                      naive_memory_bytes, parse_quantity)


class ReproduceProblem(unittest.TestCase):
    def test_naive_linter_reads_512m_as_512_mebibytes(self):
        self.assertEqual(naive_memory_bytes("512m"), 512 * MIB)

    def test_kubernetes_reads_512m_as_half_a_byte(self):
        self.assertEqual(parse_quantity("512m"), Decimal("0.512"))

    def test_naive_linter_treats_gigabytes_and_gibibytes_the_same(self):
        self.assertEqual(naive_memory_bytes("1G"), naive_memory_bytes("1Gi"))


class FixExactQuantityParsing(unittest.TestCase):
    def test_binary_suffixes(self):
        self.assertEqual(memory_limit_bytes("512Mi"), 536_870_912)
        self.assertEqual(memory_limit_bytes("1Gi"), 1_073_741_824)

    def test_decimal_suffixes(self):
        self.assertEqual(memory_limit_bytes("512M"), 512_000_000)
        self.assertEqual(memory_limit_bytes("1G"), 1_000_000_000)

    def test_plain_bytes(self):
        self.assertEqual(memory_limit_bytes("134217728"), 128 * MIB)

    def test_fractional_value_with_suffix(self):
        self.assertEqual(memory_limit_bytes("1.5Gi"), 1_610_612_736)

    def test_lowercase_m_memory_is_rejected_with_a_hint(self):
        with self.assertRaises(InvalidQuantity) as caught:
            memory_limit_bytes("512m")
        self.assertIn("did you mean 512Mi", str(caught.exception))

    def test_tiny_value_without_m_suffix_has_no_mi_hint(self):
        with self.assertRaises(InvalidQuantity) as caught:
            memory_limit_bytes("512")
        self.assertNotIn("did you mean", str(caught.exception))

    def test_wrong_case_binary_suffix_is_rejected(self):
        with self.assertRaises(InvalidQuantity):
            parse_quantity("512mi")

    def test_garbage_is_rejected(self):
        with self.assertRaises(InvalidQuantity):
            parse_quantity("lots")

    def test_cpu_millicores_still_parse(self):
        self.assertEqual(parse_quantity("250m"), Decimal("0.250"))

    def test_lint_reports_only_bad_containers(self):
        errors = lint_container_memory({"api": "512Mi", "sidecar": "64m"})
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("sidecar:"))


if __name__ == "__main__":
    unittest.main()
