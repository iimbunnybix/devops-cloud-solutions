import secrets
import tempfile
import unittest
from pathlib import Path

from solution import (EXPECTED_KEY_LENGTH, FakePaymentProvider, SecretFormatError, charge,
                      fingerprint, load_key, naive_load_key, strip_line_ending)

BODY = b'{"amount": 1999, "currency": "EUR"}'


class SecretFileTestCase(unittest.TestCase):
    """Each test gets a fresh random key (never a literal) and a temp folder."""

    def setUp(self):
        self.key = secrets.token_hex(EXPECTED_KEY_LENGTH // 2)
        self.provider = FakePaymentProvider(self.key)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def write_secret(self, contents: str) -> Path:
        path = Path(self.folder.name) / "payment-key"
        path.write_text(contents, newline="")
        return path


class ReproduceProblem(SecretFileTestCase):
    def test_key_written_with_echo_is_rejected_by_the_provider(self):
        path = self.write_secret(self.key + "\n")  # what `echo "$KEY" > file` writes
        self.assertEqual(charge(self.provider, naive_load_key(path), BODY), 401)

    def test_key_written_without_newline_worked(self):
        path = self.write_secret(self.key)  # the old secret, created with printf
        self.assertEqual(charge(self.provider, naive_load_key(path), BODY), 200)


class FixStripLineEnding(SecretFileTestCase):
    def test_key_written_with_echo_now_works(self):
        path = self.write_secret(self.key + "\n")
        self.assertEqual(charge(self.provider, load_key(path), BODY), 200)

    def test_windows_line_ending_is_removed(self):
        path = self.write_secret(self.key + "\r\n")
        self.assertEqual(load_key(path), self.key)

    def test_key_without_newline_is_unchanged(self):
        self.assertEqual(strip_line_ending(self.key), self.key)


class FixValidateAtStartup(SecretFileTestCase):
    def assert_rejected_without_leaking(self, contents: str, expected_message: str):
        path = self.write_secret(contents)
        with self.assertRaises(SecretFormatError) as raised:
            load_key(path)
        self.assertIn(expected_message, str(raised.exception))
        self.assertNotIn(self.key[:16], str(raised.exception))

    def test_leading_space_is_reported(self):
        self.assert_rejected_without_leaking(" " + self.key, "whitespace")

    def test_truncated_key_reports_its_length(self):
        self.assert_rejected_without_leaking(self.key[:40], "has 40 characters")

    def test_non_hex_key_is_rejected(self):
        self.assert_rejected_without_leaking("z" * EXPECTED_KEY_LENGTH, "not hexadecimal")

    def test_empty_file_is_rejected(self):
        self.assert_rejected_without_leaking("\n", "has 0 characters")

    def test_fingerprint_is_short_and_differs_with_a_newline(self):
        self.assertEqual(len(fingerprint(self.key)), 8)
        self.assertNotEqual(fingerprint(self.key), fingerprint(self.key + "\n"))


if __name__ == "__main__":
    unittest.main()
