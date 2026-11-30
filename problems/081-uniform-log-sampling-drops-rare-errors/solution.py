"""Sample logs to cut cost without throwing away the rare lines that matter.

To cut the log bill, the shipper was set to keep a uniform 1% of lines. That
keeps 1% of the noise, but also only 1% of a handful of payment errors, so
the errors behind an incident were never indexed. This sampler keeps every
WARNING-and-above line, always keeps the first few occurrences of each message
template in a time window (so a new kind of line is seen at least once), and
samples only the remaining repetitive lines. Each kept line records its
sample rate so dashboards can multiply counts back up.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass

DEFAULT_SAMPLE_RATE = 0.01      # keep 1% of repetitive low-severity lines
FIRST_SEEN_PER_WINDOW = 5       # always keep this many of each template per window
WINDOW_SECONDS = 60
ALWAYS_KEEP_LEVELS = ("WARNING", "ERROR", "CRITICAL")

# Numbers, hex ids and quoted values vary per line; replacing them groups
# "order 123 failed" and "order 456 failed" under one template.
VARIABLE_PARTS = re.compile(r"0x[0-9a-fA-F]+|\d+|'[^']*'|\"[^\"]*\"")


@dataclass(frozen=True)
class LogLine:
    """One log record as the shipper sees it."""

    timestamp: float      # seconds
    level: str
    message: str


@dataclass(frozen=True)
class KeptLine:
    """A line that will be shipped, with the rate it was sampled at."""

    line: LogLine
    sample_rate: float    # 1.0 means "every such line is kept"


# --- original version ----------------------------------------------------
def naive_sample(lines: list[LogLine], rate: float, rng: random.Random) -> list[LogLine]:
    """The bug: every line has the same chance, so rare errors usually vanish."""
    kept = []
    for line in lines:
        if rng.random() < rate:
            kept.append(line)
    return kept


# --- fixed version -------------------------------------------------------
def message_template(message: str) -> str:
    """Collapse the variable parts of a message so repeats share one key."""
    return VARIABLE_PARTS.sub("<v>", message)


class PrioritySampler:
    """Keep important and novel lines; sample only the repetitive rest."""

    def __init__(self, rng: random.Random, rate: float = DEFAULT_SAMPLE_RATE,
                 first_seen: int = FIRST_SEEN_PER_WINDOW,
                 window_seconds: float = WINDOW_SECONDS) -> None:
        if not 0.0 < rate <= 1.0:
            raise ValueError("rate must be in (0, 1]")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.rng = rng
        self.rate = rate
        self.first_seen = first_seen
        self.window_seconds = window_seconds
        self.current_window = None
        self.seen_in_window: dict[str, int] = {}

    def _start_window_if_needed(self, timestamp: float) -> None:
        """Reset first-seen counters when a new time window begins."""
        window = int(timestamp // self.window_seconds)
        if window != self.current_window:
            self.current_window = window
            self.seen_in_window = {}

    def decide(self, line: LogLine) -> KeptLine | None:
        """Return the line with its sample rate if it should be shipped, else None."""
        if line.level.upper() in ALWAYS_KEEP_LEVELS:
            return KeptLine(line, 1.0)
        self._start_window_if_needed(line.timestamp)
        template = message_template(line.message)
        count = self.seen_in_window.get(template, 0) + 1
        self.seen_in_window[template] = count
        if count <= self.first_seen:
            # WHY: a brand-new kind of line (often the first sign of a
            # problem) is shipped at least a few times per window.
            return KeptLine(line, 1.0)
        if self.rng.random() < self.rate:
            return KeptLine(line, self.rate)
        return None

    def sample(self, lines: list[LogLine]) -> list[KeptLine]:
        """Run every line through ``decide`` and return the ones to ship."""
        kept = []
        for line in lines:
            decision = self.decide(line)
            if decision is not None:
                kept.append(decision)
        return kept


def estimated_count(kept: list[KeptLine], template: str) -> float:
    """Estimate how many lines of a template were produced, from the kept sample.

    WHY: each kept line stands for 1 / sample_rate original lines, so counts
    on dashboards stay roughly right even though most lines were dropped.
    """
    total = 0.0
    for item in kept:
        if message_template(item.line.message) == template:
            total += 1.0 / item.sample_rate
    return total
