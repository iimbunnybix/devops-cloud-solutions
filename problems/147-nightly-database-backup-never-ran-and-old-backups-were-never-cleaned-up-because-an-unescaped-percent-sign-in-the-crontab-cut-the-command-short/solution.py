"""Find and fix crontab commands that cron cuts short at an unescaped ``%``.

A nightly backup line used ``$(date +%Y-%m-%d)`` in its file name. In the
command field of a crontab, cron turns every unescaped ``%`` into a newline
and sends everything after the first one to the command's standard input
(man 5 crontab). The shell only ever saw ``pg_dump ... $(date +``, failed
with a syntax error, and the cleanup after it never ran either.

The fix models cron's exact rule (``parse_cron_command``) so the effective
command can be shown, and a linter/fixer escapes each unescaped ``%`` as
``\\%``, or advises moving a long command into a script.
"""
from __future__ import annotations

from dataclasses import dataclass

PERCENT = "%"
BACKSLASH = "\\"
NEWLINE = "\n"
SCHEDULE_FIELD_COUNT = 5        # minute hour day-of-month month day-of-week
NICKNAME_PREFIX = "@"           # @daily, @reboot, ... replace all five fields
MAX_INLINE_COMMAND_CHARS = 100  # longer than this belongs in a script
MAX_INLINE_PERCENT_SIGNS = 3    # more than this is hard to escape correctly


@dataclass(frozen=True)
class CronCommand:
    """What cron really runs: the shell command and the data piped to stdin."""
    command: str
    stdin: str | None   # None means no % at all, so stdin is empty


@dataclass(frozen=True)
class LintResult:
    line: str
    unescaped_percent_signs: int
    effective_command: str
    fixed_line: str
    advice: list[str]


def split_crontab_line(line: str) -> tuple[str, str]:
    """Split a crontab entry into (schedule, command text)."""
    field_count = 1 if line.lstrip().startswith(NICKNAME_PREFIX) else SCHEDULE_FIELD_COUNT
    parts = line.split(None, field_count)
    if len(parts) <= field_count:
        raise ValueError(f"not a crontab entry: {line!r}")
    schedule = " ".join(parts[:field_count])
    return schedule, parts[field_count]


# --- the original, buggy crontab line -------------------------------------------
def naive_backup_line(database: str, backup_dir: str) -> str:
    """The line as it was written: %Y-%m-%d copied from an interactive shell."""
    return (f"0 2 * * * pg_dump {database} | gzip > {backup_dir}/{database}-$(date +%Y-%m-%d).sql.gz"
            f" && find {backup_dir} -name '*.sql.gz' -mtime +14 -delete")


# --- cron's rule, modelled exactly ------------------------------------------------
def unescape_segment(segment: str) -> str:
    """Turn \\% into %; every other backslash stays, as cron leaves it."""
    return segment.replace(BACKSLASH + PERCENT, PERCENT)


def split_on_unescaped_percent(text: str) -> list[str]:
    """Split text at each % not preceded by an escaping backslash."""
    segments: list[str] = []
    current = ""
    escaped = False
    for char in text:
        # A backslash only escapes the very next character, so "\\%" still splits.
        if char == PERCENT and not escaped:
            segments.append(current)
            current = ""
        else:
            current += char
        escaped = char == BACKSLASH and not escaped
    segments.append(current)
    return segments


def parse_cron_command(command_text: str) -> CronCommand:
    """Apply man 5 crontab: text before the first % runs, the rest is stdin."""
    segments = [unescape_segment(part) for part in split_on_unescaped_percent(command_text)]
    if len(segments) == 1:
        return CronCommand(segments[0], None)
    return CronCommand(segments[0], NEWLINE.join(segments[1:]))


def effective_command(line: str) -> CronCommand:
    """What cron actually hands to /bin/sh for a full crontab line."""
    _, command_text = split_crontab_line(line)
    return parse_cron_command(command_text)


# --- the fix: lint and escape -----------------------------------------------------
def count_unescaped_percent(command_text: str) -> int:
    """Number of % signs cron would treat as newlines."""
    return len(split_on_unescaped_percent(command_text)) - 1


def escape_percent(command_text: str) -> str:
    """Escape every unescaped % so cron passes it through as a literal %."""
    segments = split_on_unescaped_percent(command_text)
    return (BACKSLASH + PERCENT).join(segments)


def advice_for(command_text: str, unescaped: int) -> list[str]:
    """Human-readable findings for one command."""
    advice: list[str] = []
    if unescaped:
        advice.append(f"{unescaped} unescaped % would become newlines; "
                      f"cron would run only: {parse_cron_command(command_text).command!r}")
    total_percent = command_text.count(PERCENT)
    # Long or %-heavy one-liners are where escaping mistakes hide: a script
    # file is ordinary shell, where % needs no escaping at all.
    if len(command_text) > MAX_INLINE_COMMAND_CHARS or total_percent > MAX_INLINE_PERCENT_SIGNS:
        advice.append("move this command into a script and call the script from cron")
    return advice


def lint_crontab_line(line: str) -> LintResult:
    """Report unescaped % in one entry and return a corrected line."""
    schedule, command_text = split_crontab_line(line)
    unescaped = count_unescaped_percent(command_text)
    fixed_line = f"{schedule} {escape_percent(command_text)}"
    return LintResult(line, unescaped, parse_cron_command(command_text).command,
                      fixed_line, advice_for(command_text, unescaped))


def is_crontab_entry(line: str) -> bool:
    """Skip blank lines, comments and VAR=value environment settings."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return False
    first_word = stripped.split()[0]
    return "=" not in first_word


def lint_crontab(text: str) -> list[LintResult]:
    """Lint every entry of a crontab file that has something to report."""
    findings: list[LintResult] = []
    for line in text.splitlines():
        if not is_crontab_entry(line):
            continue
        result = lint_crontab_line(line)
        if result.advice:
            findings.append(result)
    return findings


def fix_crontab(text: str) -> str:
    """Return the crontab with every unescaped % in every entry escaped."""
    fixed_lines: list[str] = []
    for line in text.splitlines():
        if is_crontab_entry(line):
            line = lint_crontab_line(line).fixed_line
        fixed_lines.append(line)
    return NEWLINE.join(fixed_lines) + NEWLINE
