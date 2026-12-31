"""Load mounted secret files without the trailing newline, and check them at startup.

The payment service signs each request with HMAC-SHA256 using a key mounted
as a file. During a key rotation the new secret was created from a file
written with `echo`, which appends a newline. The service used the file's
bytes as-is, so it signed with "key\\n", the provider rejected every request
as "invalid signature", and nothing in the logs pointed at the newline.

The fix strips trailing line endings when reading a secret file, validates
the result against the format the provider documents (64 hex characters),
and fails at startup with a message that describes the problem (length,
stray whitespace) without ever printing the secret.
"""
from __future__ import annotations

import hashlib
import hmac
import string
from pathlib import Path

EXPECTED_KEY_LENGTH = 64  # provider issues 32-byte keys as hex
HEX_CHARACTERS = frozenset(string.hexdigits)
FINGERPRINT_CHARACTERS = 8


class SecretFormatError(Exception):
    """The secret does not look like a provider key; the message never contains it."""


def sign(key: str, body: bytes) -> str:
    """HMAC-SHA256 signature the payment provider expects in a header."""
    return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


class FakePaymentProvider:
    """Accepts a request only if it is signed with the merchant's current key."""

    def __init__(self, key: str) -> None:
        self._key = key

    def charge(self, body: bytes, signature: str) -> int:
        expected = sign(self._key, body)
        if hmac.compare_digest(expected, signature):
            return 200
        return 401


def naive_load_key(path: Path) -> str:
    """Original loader: the file's full contents, newline included."""
    return path.read_text()


def strip_line_ending(raw: str) -> str:
    """Remove trailing newlines and carriage returns added by echo or editors."""
    return raw.rstrip("\r\n")


def fingerprint(key: str) -> str:
    """Short hash of the key, safe to log and compare with the provider's dashboard."""
    return hashlib.sha256(key.encode()).hexdigest()[:FINGERPRINT_CHARACTERS]


def validate_key(key: str) -> None:
    """Fail fast with a description of what is wrong, never the value itself."""
    if any(char.isspace() for char in key):
        raise SecretFormatError("payment key contains whitespace")
    if len(key) != EXPECTED_KEY_LENGTH:
        raise SecretFormatError(
            f"payment key has {len(key)} characters, expected {EXPECTED_KEY_LENGTH}")
    if not all(char in HEX_CHARACTERS for char in key):
        raise SecretFormatError("payment key has characters that are not hexadecimal")


def load_key(path: Path) -> str:
    """Fixed loader: strip the line ending, then validate before first use."""
    key = strip_line_ending(path.read_text())
    validate_key(key)
    return key


def charge(provider: FakePaymentProvider, key: str, body: bytes) -> int:
    """Send one signed charge request and return the HTTP status."""
    return provider.charge(body, sign(key, body))
