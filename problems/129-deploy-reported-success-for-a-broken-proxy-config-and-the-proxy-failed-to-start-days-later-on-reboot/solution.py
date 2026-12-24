"""Fail the deploy when a config reload is rejected, instead of finding out on reboot.

The deploy job wrote a new proxy config and sent the reload signal. The proxy
found a syntax error, logged it and kept serving with the OLD config, so the
deploy reported success. The broken file stayed on disk until a node reboot
days later, when the proxy refused to start and the site went down. This code
validates the candidate config before installing it and then confirms that the
running proxy reports the new config's hash; otherwise the deploy fails and the
previous file is put back.
"""
from __future__ import annotations

import hashlib

CONFIG_PATH = "/etc/proxy/proxy.conf"
KNOWN_SETTINGS = {"listen_port", "upstream", "timeout_seconds"}
HIGHEST_PORT = 65535


class ConfigError(ValueError):
    """The config text cannot be used by the proxy."""


class ServiceFailedToStart(RuntimeError):
    """The proxy could not start because its config file is invalid."""


class DeployFailed(RuntimeError):
    """The deploy did not end with the new config running."""


def config_hash(text: str) -> str:
    """Fingerprint of a config file, as the proxy reports it on its status page."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_config(text: str) -> dict[str, str]:
    """Parse 'key = value' lines; raise ConfigError exactly where the proxy would."""
    settings: dict[str, str] = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ConfigError(f"line {line_number}: expected 'key = value'")
        key, value = (part.strip() for part in line.split("=", 1))
        if key not in KNOWN_SETTINGS:
            raise ConfigError(f"line {line_number}: unknown setting {key!r}")
        settings[key] = value
    port = settings.get("listen_port", "")
    if not port.isdigit() or not 1 <= int(port) <= HIGHEST_PORT:
        raise ConfigError("listen_port must be a number from 1 to 65535")
    return settings


class FakeProxy:
    """Behaves like nginx/HAProxy: a bad reload is logged and the old config stays."""

    def __init__(self, files: dict[str, str]) -> None:
        self.files = files
        self.running_hash: str | None = None
        self.error_log: list[str] = []
        self.reload_signal_works = True

    def start(self) -> None:
        """Start from the file on disk; a broken file means no proxy at all."""
        text = self.files[CONFIG_PATH]
        try:
            parse_config(text)
        except ConfigError as error:
            self.running_hash = None
            raise ServiceFailedToStart(str(error)) from error
        self.running_hash = config_hash(text)

    def reload(self) -> None:
        """Handle the reload signal. Never raises: errors only go to the log."""
        if not self.reload_signal_works:
            return
        text = self.files[CONFIG_PATH]
        try:
            parse_config(text)
        except ConfigError as error:
            self.error_log.append(f"reload rejected, keeping old config: {error}")
            return
        self.running_hash = config_hash(text)


def naive_deploy(proxy: FakeProxy, new_text: str) -> str:
    """Original deploy: write, signal, and assume it worked."""
    proxy.files[CONFIG_PATH] = new_text
    proxy.reload()
    return "success"


def safe_deploy(proxy: FakeProxy, new_text: str) -> str:
    """Validate, install, reload and confirm; restore the old file on any failure."""
    # Step 1: reject a bad config before it ever touches the live path, so a
    # later restart can never pick it up.
    try:
        parse_config(new_text)
    except ConfigError as error:
        raise DeployFailed(f"candidate config is invalid: {error}") from error

    previous_text = proxy.files[CONFIG_PATH]
    # Step 2: one assignment stands in for write-to-temp-then-rename, so readers
    # see either the whole old file or the whole new one.
    proxy.files[CONFIG_PATH] = new_text
    proxy.reload()

    # Step 3: the signal gives no answer, so ask the proxy what it is running.
    if proxy.running_hash != config_hash(new_text):
        proxy.files[CONFIG_PATH] = previous_text
        raise DeployFailed("proxy is not running the new config; previous file restored")
    return "success"
