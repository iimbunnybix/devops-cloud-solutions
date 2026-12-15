"""Keep feature flags at their last known values when the flag service is down.

A shop's new checkout was fully rolled out behind a feature flag. When the
flag service had an outage, the client answered "off" for every flag, so all
customers were sent to an old checkout that no longer worked. Here the client
keeps the last values it received in memory and on disk, so neither an outage
nor a restart during one changes behaviour. Each flag also has its own default
for the case that no value was ever received.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

# Alert when the values in use have not been confirmed for this long.
STALE_AFTER_SECONDS = 300.0


class FlagServiceDown(Exception):
    """The flag service did not answer."""


class FlagService(Protocol):
    def fetch_all(self) -> dict[str, bool]: ...


class Clock(Protocol):
    def now(self) -> float: ...


def naive_is_enabled(service: FlagService, flag: str) -> bool:
    """Original client: any problem with the flag service means "off"."""
    try:
        return service.fetch_all().get(flag, False)
    except FlagServiceDown:
        return False


def parse_flags(text: str) -> dict[str, bool] | None:
    """Read saved flags; return None if the content is damaged."""
    try:
        values = json.loads(text)
    except ValueError:
        return None
    if not isinstance(values, dict):
        return None
    for value in values.values():
        if not isinstance(value, bool):
            return None
    return values


@dataclass
class FlagFile:
    """The last received flags on local disk, so that a restarted process has them."""
    path: Path

    def save(self, values: dict[str, bool]) -> None:
        """Write a temporary file, then swap it in, so a crash never leaves half a file."""
        temporary_path = self.path.with_suffix(".tmp")
        temporary_path.write_text(json.dumps(values), encoding="utf-8")
        os.replace(temporary_path, self.path)

    def load(self) -> dict[str, bool]:
        """Return the saved flags, or nothing if the file is missing or damaged."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return {}
        return parse_flags(text) or {}


@dataclass
class FlagClient:
    """Answers flag checks from memory; only refresh() talks to the flag service."""
    service: FlagService
    flag_file: FlagFile
    clock: Clock
    # What each flag should be if its value was never received. Choose the
    # behaviour that is safe today, which after a full rollout is usually "on".
    defaults: dict[str, bool]
    values: dict[str, bool] = field(init=False)
    last_success: float | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.values = self.flag_file.load()

    def refresh(self) -> bool:
        """Call at startup and then regularly in the background; True if it worked."""
        try:
            received = self.service.fetch_all()
        except FlagServiceDown:
            # Keep the current values: old flags are better than invented ones.
            return False
        self.values = dict(received)
        self.last_success = self.clock.now()
        try:
            self.flag_file.save(self.values)
        except OSError:
            # A full disk must not stop the new values from being used.
            pass
        return True

    def is_enabled(self, flag: str) -> bool:
        """Last known value first, then the flag's own default."""
        if flag in self.values:
            return self.values[flag]
        # An unknown name raises KeyError: a typing mistake should fail in tests.
        return self.defaults[flag]

    def is_stale(self) -> bool:
        """True when on-call should know that flag changes are not arriving."""
        if self.last_success is None:
            return True
        return self.clock.now() - self.last_success > STALE_AFTER_SECONDS
