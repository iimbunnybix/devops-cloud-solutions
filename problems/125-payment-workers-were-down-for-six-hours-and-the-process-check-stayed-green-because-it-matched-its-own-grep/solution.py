"""A process check that matches the program, not any line containing its name.

The monitoring check ran `ps -eo pid,ppid,args | grep payment-worker` and
reported "running" when at least one line came back. The grep command itself
contains "payment-worker", so it always found at least one line: the check
stayed green for six hours while every worker was dead. Editors and `tail -f`
on the worker's log matched too. This module parses each command line, works
out which program it runs (looking past interpreters such as python3), skips
the checker's own process, and alerts when fewer workers run than expected.
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass

# Programs that run a script: the script, not the interpreter, is the program.
INTERPRETERS = frozenset({"python", "python3", "node", "ruby", "perl", "bash", "sh"})


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    parent_pid: int
    command_line: str


def naive_count_running(processes: list[ProcessInfo], name: str) -> int:
    """Original check: `ps | grep name | wc -l`, a substring match on every line."""
    count = 0
    for process in processes:
        if name in process.command_line:
            count += 1
    return count


def split_command_line(command_line: str) -> list[str]:
    """Split like a shell would; fall back to spaces if quoting is broken."""
    try:
        return shlex.split(command_line)
    except ValueError:
        return command_line.split()


def program_name(command_line: str) -> str:
    """Name of the program a command line runs, e.g. 'payment-worker'.

    For 'python3 -u /opt/app/payment-worker --queue high' the program is the
    script, so interpreter options (starting with '-') are skipped.
    """
    arguments = split_command_line(command_line)
    if not arguments:
        return ""
    program = os.path.basename(arguments[0])
    if program not in INTERPRETERS:
        return program
    for argument in arguments[1:]:
        if not argument.startswith("-"):
            return os.path.basename(argument)
    return program


def find_workers(processes: list[ProcessInfo], name: str, checker_pid: int) -> list[ProcessInfo]:
    """Processes whose program is exactly `name`, excluding the checker and its children."""
    workers = []
    for process in processes:
        # The checker and the commands it starts (ps, grep) are not workers.
        if process.pid == checker_pid or process.parent_pid == checker_pid:
            continue
        if program_name(process.command_line) == name:
            workers.append(process)
    return workers


def check_workers(processes: list[ProcessInfo], name: str, expected: int,
                  checker_pid: int) -> str | None:
    """Alert text if fewer than `expected` workers run, otherwise None."""
    if expected < 1:
        raise ValueError("expected worker count must be at least 1")
    running = len(find_workers(processes, name, checker_pid))
    if running < expected:
        return f"{name}: {running} of {expected} workers running"
    return None
