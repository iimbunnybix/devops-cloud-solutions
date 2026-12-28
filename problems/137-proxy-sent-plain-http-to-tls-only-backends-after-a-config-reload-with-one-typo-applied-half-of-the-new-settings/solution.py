"""Apply a reloaded config all at once or not at all.

An internal proxy re-read its config file on SIGHUP and applied each setting
as soon as it parsed that line. A migration changed the upstream hosts to a
new TLS-only cluster and set ``upstream_tls = true`` further down, but a typo
on a line in between made the reload fail halfway. The proxy kept running with
the new hosts and the old ``upstream_tls = false``, and every request failed.

The fix parses and validates the whole file into a new immutable config, then
swaps one reference. A failed reload changes nothing, and it is recorded so it
can be alerted on instead of being visible only in a log line.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

MAX_TIMEOUT_SECONDS = 300.0


class ConfigError(ValueError):
    """The config file cannot be used."""


@dataclass(frozen=True)
class ProxyConfig:
    upstream_hosts: tuple[str, ...]
    upstream_tls: bool
    timeout_seconds: float


def parse_bool(text: str) -> bool:
    """Accept only 'true'/'false', so 'ture' is an error rather than False."""
    if text == "true":
        return True
    if text == "false":
        return False
    raise ConfigError(f"expected true or false, got {text!r}")


def parse_setting(key: str, raw_value: str) -> tuple[str, object]:
    """Convert one 'key = value' pair into a typed field value."""
    if key == "upstream_hosts":
        return key, tuple(host.strip() for host in raw_value.split(",") if host.strip())
    if key == "upstream_tls":
        return key, parse_bool(raw_value)
    if key == "timeout_seconds":
        try:
            return key, float(raw_value)
        except ValueError:
            raise ConfigError(f"timeout_seconds is not a number: {raw_value!r}") from None
    raise ConfigError(f"unknown setting {key!r}")


def parse_lines(text: str):
    """Yield (line_number, key, raw_value) for every non-blank, non-comment line."""
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            raise ConfigError(f"line {line_number}: expected 'key = value'")
        key, raw_value = stripped.split("=", 1)
        yield line_number, key.strip(), raw_value.strip()


class NaiveProxy:
    """Original reload: changes the live config line by line."""

    def __init__(self, config: ProxyConfig) -> None:
        self.config = config

    def reload(self, text: str) -> None:
        """Apply each setting as it is parsed; an error leaves a half-applied config."""
        for line_number, key, raw_value in parse_lines(text):
            field_name, value = parse_setting(key, raw_value)
            self.config = replace(self.config, **{field_name: value})


def validate(config: ProxyConfig) -> None:
    """Checks that need the whole config, not one line."""
    if not config.upstream_hosts:
        raise ConfigError("upstream_hosts must not be empty")
    if not 0 < config.timeout_seconds <= MAX_TIMEOUT_SECONDS:
        raise ConfigError(f"timeout_seconds must be in (0, {MAX_TIMEOUT_SECONDS}]")


def build_config(text: str, current: ProxyConfig) -> ProxyConfig:
    """Parse the full file into a new config; settings not in the file keep their value."""
    changes: dict[str, object] = {}
    for line_number, key, raw_value in parse_lines(text):
        try:
            field_name, value = parse_setting(key, raw_value)
        except ConfigError as error:
            raise ConfigError(f"line {line_number}: {error}") from None
        changes[field_name] = value
    candidate = replace(current, **changes)
    validate(candidate)
    return candidate


class SafeProxy:
    """Reload builds a complete new config first and swaps it in one step."""

    def __init__(self, config: ProxyConfig) -> None:
        self.config = config
        self.last_reload_ok = True
        self.last_reload_error = ""

    def reload(self, text: str) -> bool:
        """Return True if the new config is live; on failure keep the old one."""
        try:
            candidate = build_config(text, self.config)
        except ConfigError as error:
            # Exposed as a metric/health field: a silent failed reload means the
            # next deploy assumes settings that are not actually running.
            self.last_reload_ok = False
            self.last_reload_error = str(error)
            return False
        # A single assignment: request handlers see the old or the new config, never a mix.
        self.config = candidate
        self.last_reload_ok = True
        self.last_reload_error = ""
        return True
