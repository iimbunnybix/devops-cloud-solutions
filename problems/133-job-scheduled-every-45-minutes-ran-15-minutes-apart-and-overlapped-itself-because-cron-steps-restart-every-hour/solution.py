"""Catch cron step values that do not mean "every N", and schedule true intervals.

A warehouse export job was given the cron minute field ``*/45`` to run "every
45 minutes". Cron steps count from the start of the field's range and reset
every hour, so ``*/45`` means minutes 0 and 45: runs are 45 minutes apart,
then 15. The job takes about 20 minutes, so the :45 run was still writing when
the :00 run started, and the two corrupted each other's output. This module
expands cron fields to the real run times, lints schedules whose gaps are
uneven, and offers a fixed-interval scheduler for intervals cron cannot express.
"""
from __future__ import annotations

MINUTES_PER_HOUR = 60
MINUTES_PER_DAY = 24 * 60
# Valid values per cron field, inclusive.
FIELD_RANGES = {"minute": (0, 59), "hour": (0, 23)}


def expand_part(part: str, low: int, high: int) -> set[int]:
    """Expand one comma-separated part such as '*', '5', '10-20' or '*/15'."""
    step = 1
    if "/" in part:
        part, step_text = part.split("/", 1)
        step = int(step_text)
        if step < 1:
            raise ValueError(f"step must be at least 1, got {step}")
    if part == "*":
        start, end = low, high
    elif "-" in part:
        start_text, end_text = part.split("-", 1)
        start, end = int(start_text), int(end_text)
    else:
        start = int(part)
        # 'N/step' means 'from N to the end of the range, every step'.
        end = high if step > 1 else start
    if start < low or end > high or start > end:
        raise ValueError(f"{part!r} is outside {low}-{high}")
    # The step counts from `start`, not from the previous run: this is the
    # rule that makes '*/45' mean {0, 45} instead of "every 45 minutes".
    return set(range(start, end + 1, step))


def expand_field(expression: str, field: str) -> list[int]:
    """Return the sorted values a cron field matches, e.g. '*/45' -> [0, 45]."""
    low, high = FIELD_RANGES[field]
    values: set[int] = set()
    for part in expression.split(","):
        values |= expand_part(part, low, high)
    return sorted(values)


def run_times_in_day(minute_expr: str, hour_expr: str = "*") -> list[int]:
    """All run times in one day, as minutes after midnight."""
    times = []
    for hour in expand_field(hour_expr, "hour"):
        for minute in expand_field(minute_expr, "minute"):
            times.append(hour * MINUTES_PER_HOUR + minute)
    return times


def gaps_between_runs(run_times: list[int]) -> list[int]:
    """Minutes from each run to the next, including the wrap into the next day."""
    gaps = []
    for index, start in enumerate(run_times):
        if index + 1 < len(run_times):
            gaps.append(run_times[index + 1] - start)
        else:
            gaps.append(run_times[0] + MINUTES_PER_DAY - start)
    return gaps


def naive_assumed_gap(minute_expr: str) -> int:
    """What the engineer assumed: '*/N' runs every N minutes."""
    return int(minute_expr.split("/")[1])


def lint_schedule(minute_expr: str, hour_expr: str = "*",
                  job_duration_minutes: int = 0) -> list[str]:
    """Warn when runs are unevenly spaced or shorter apart than the job takes."""
    gaps = gaps_between_runs(run_times_in_day(minute_expr, hour_expr))
    warnings = []
    if min(gaps) != max(gaps):
        warnings.append(f"uneven gaps: runs are between {min(gaps)} and {max(gaps)} "
                        "minutes apart; cron steps restart every hour/day")
    if job_duration_minutes > min(gaps):
        warnings.append(f"job takes {job_duration_minutes} min but the shortest gap is "
                        f"{min(gaps)} min: runs will overlap")
    return warnings


def count_overlaps(run_times: list[int], job_duration_minutes: int) -> int:
    """How many runs start while the previous run is still going."""
    overlaps = 0
    for gap in gaps_between_runs(run_times):
        if gap < job_duration_minutes:
            overlaps += 1
    return overlaps


def fixed_interval_run_times(interval_minutes: int, first_run: int = 0) -> list[int]:
    """Run times for a true fixed interval (what systemd timers or a loop give you).

    Times continue across midnight, so they are not reset each day like cron.
    Here we return those that fall in the first day.
    """
    if interval_minutes < 1:
        raise ValueError("interval must be at least one minute")
    return list(range(first_run, MINUTES_PER_DAY, interval_minutes))
