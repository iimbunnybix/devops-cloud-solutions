"""Load deploy config by an explicit schema instead of guessing types from values.

The deploy tool read `key: value` files with YAML-1.1-style implicit typing: an
unquoted value that *looks* like a number or a boolean is turned into one. So
`release: 1.10` became the float 1.1 (and release 1.1 was deployed),
`country: NO` became False (Norway was dropped from the rollout) and
`billing_account: 012345` was read as an octal number.

The fix keeps every value as the exact text that was written and converts it
only when the schema says that key is an int or a bool. Values that cannot be
converted without changing their meaning are rejected with a clear error.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Spellings YAML 1.1 treats as booleans when they are unquoted.
TRUE_WORDS = {"true", "yes", "on", "y"}
FALSE_WORDS = {"false", "no", "off", "n"}
NULL_WORDS = {"null", "~", ""}

DECIMAL_INT = re.compile(r"[-+]?(0|[1-9][0-9]*)")
OCTAL_INT = re.compile(r"[-+]?0[0-7]+")
FLOAT_NUMBER = re.compile(r"[-+]?([0-9]+\.[0-9]*|\.[0-9]+)([eE][-+]?[0-9]+)?")
OCTAL_BASE = 8

STRING = "string"
INT = "int"
BOOL = "bool"


class ConfigError(ValueError):
    """Raised when the config file does not match the schema."""


def split_lines(text: str) -> list[tuple[str, str]]:
    """Return (key, raw value) pairs, skipping blank lines and comments."""
    pairs = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ConfigError(f"line {line_number}: expected 'key: value'")
        key, raw_value = stripped.split(":", 1)
        pairs.append((key.strip(), raw_value.strip()))
    return pairs


def unquote(raw_value: str) -> tuple[str, bool]:
    """Strip matching quotes. Returns (text, was_quoted)."""
    for quote in ('"', "'"):
        if len(raw_value) >= 2 and raw_value.startswith(quote) and raw_value.endswith(quote):
            return raw_value[1:-1], True
    return raw_value, False


def naive_parse_scalar(raw_value: str) -> object:
    """Original loader: guess the type from what the value looks like."""
    text, was_quoted = unquote(raw_value)
    if was_quoted:
        return text
    lowered = text.lower()
    if lowered in TRUE_WORDS:
        return True
    if lowered in FALSE_WORDS:
        return False
    if lowered in NULL_WORDS:
        return None
    # YAML 1.1 reads a leading zero as octal: 012345 -> 5349.
    if OCTAL_INT.fullmatch(text):
        return int(text, OCTAL_BASE)
    if DECIMAL_INT.fullmatch(text):
        return int(text)
    if FLOAT_NUMBER.fullmatch(text):
        return float(text)
    return text


def naive_load(text: str) -> dict[str, object]:
    """Original loader: every value goes through type guessing."""
    config = {}
    for key, raw_value in split_lines(text):
        config[key] = naive_parse_scalar(raw_value)
    return config


def convert_int(key: str, text: str) -> int:
    """Accept only plain decimal integers whose text survives a round trip."""
    if not DECIMAL_INT.fullmatch(text):
        # Rejects "012" (octal or zip code?), "1.0", "1e3" and words.
        raise ConfigError(f"{key}: {text!r} is not a plain integer")
    value = int(text)
    if str(value) != text.lstrip("+"):
        raise ConfigError(f"{key}: {text!r} would change when read as an integer")
    return value


def convert_bool(key: str, text: str) -> bool:
    """Accept the usual boolean spellings, but only for keys declared as bool."""
    lowered = text.lower()
    if lowered in TRUE_WORDS:
        return True
    if lowered in FALSE_WORDS:
        return False
    raise ConfigError(f"{key}: {text!r} is not true/false")


def convert_value(key: str, text: str, kind: str) -> object:
    """Turn the written text into the type the schema declares for this key."""
    if kind == STRING:
        # The point of the fix: strings stay exactly as written.
        return text
    if kind == INT:
        return convert_int(key, text)
    if kind == BOOL:
        return convert_bool(key, text)
    raise ConfigError(f"{key}: unknown schema type {kind!r}")


def load_with_schema(text: str, schema: dict[str, str]) -> dict[str, object]:
    """Fixed loader: types come from the schema, never from the value's shape."""
    config: dict[str, object] = {}
    for key, raw_value in split_lines(text):
        if key not in schema:
            raise ConfigError(f"{key}: not in schema")
        if key in config:
            raise ConfigError(f"{key}: defined twice")
        value_text, _ = unquote(raw_value)
        config[key] = convert_value(key, value_text, schema[key])
    missing = sorted(set(schema) - set(config))
    if missing:
        raise ConfigError(f"missing keys: {', '.join(missing)}")
    return config


def canonical_text(value: object) -> str:
    """How a guessed value would be written back out."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    return str(value)


def find_type_guessing_changes(text: str) -> dict[str, tuple[str, str]]:
    """Lint existing files: keys whose meaning the naive loader silently changes.

    Returns key -> (written text, what the naive loader turned it into).
    """
    changes = {}
    for key, raw_value in split_lines(text):
        written, was_quoted = unquote(raw_value)
        guessed = canonical_text(naive_parse_scalar(raw_value))
        if not was_quoted and guessed != written:
            changes[key] = (written, guessed)
    return changes
