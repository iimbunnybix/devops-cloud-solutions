"""Container whose PID 1 is a shell that never forwards SIGTERM.

The image started the app with ``CMD python server.py`` (shell form), which
runs ``/bin/sh -c "python server.py"``. The shell becomes PID 1 and the app is
its child. On stop, the runtime sends SIGTERM to PID 1 only. The shell does not
pass it on, and the kernel ignores signals to PID 1 that have no handler, so
nothing happened until the 30 s grace period ended and everything was
SIGKILLed, cutting off the requests in flight. The app's graceful-shutdown
code never ran.

The fix makes the signal reach the app: exec form (the app is PID 1), ``exec``
in wrapper scripts, or a tiny init such as tini that forwards signals. A check
for Dockerfile CMD/ENTRYPOINT lines catches the mistake before it ships.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

GRACE_SECONDS = 30
REQUEST_SECONDS = 3
SECONDS_BETWEEN_REQUESTS = 1

PID1_SHELL_WRAPPER = "shell-wrapper"   # sh -c "python server.py"
PID1_APP = "app"                       # exec form: the app itself is PID 1
PID1_TINY_INIT = "tiny-init"           # tini/dumb-init forwarding to the app


@dataclass
class StopReport:
    seconds_to_exit: int
    killed: bool
    dropped_requests: int
    completed_requests: int


def app_receives_sigterm(pid1_kind: str) -> bool:
    """Does SIGTERM sent to PID 1 reach the application's handler?"""
    if pid1_kind == PID1_SHELL_WRAPPER:
        # sh waits for its child and has no SIGTERM handler as PID 1.
        return False
    return pid1_kind in (PID1_APP, PID1_TINY_INIT)


def simulate_stop(pid1_kind: str, in_flight_remaining: list[int],
                  grace_seconds: int = GRACE_SECONDS) -> StopReport:
    """Simulate ``docker stop`` / pod termination one second at a time.

    Until the app sees SIGTERM it keeps accepting a new request every second
    from existing keep-alive connections; once it sees SIGTERM it stops
    accepting and exits when in-flight requests are done.
    """
    draining = app_receives_sigterm(pid1_kind)
    remaining = list(in_flight_remaining)
    completed = 0
    for second in range(grace_seconds):
        if not draining and second % SECONDS_BETWEEN_REQUESTS == 0:
            remaining.append(REQUEST_SECONDS)
        still_running = []
        for left in remaining:
            if left <= 1:
                completed += 1
            else:
                still_running.append(left - 1)
        remaining = still_running
        if draining and not remaining:
            return StopReport(second + 1, False, 0, completed)
    # Grace period over: SIGKILL ends every request still in progress.
    return StopReport(grace_seconds, True, len(remaining), completed)


def parse_command(line: str) -> tuple[str, list[str] | str]:
    """Split 'CMD ...' into (instruction, exec-form list or shell-form string)."""
    instruction, _, argument = line.strip().partition(" ")
    argument = argument.strip()
    if argument.startswith("["):
        return instruction.upper(), json.loads(argument)
    return instruction.upper(), argument


def forwards_signals(line: str) -> bool:
    """True if a Dockerfile CMD/ENTRYPOINT line lets SIGTERM reach the app."""
    _, command = parse_command(line)
    if isinstance(command, str):
        # Shell form always runs under /bin/sh -c.
        return command.startswith("exec ")
    if not command:
        return False
    program = command[0].rsplit("/", 1)[-1]
    if program in ("tini", "dumb-init"):
        return True
    if program in ("sh", "bash") and len(command) >= 3 and command[1] == "-c":
        # A shell wrapper is fine only if it execs the app, replacing itself.
        return command[2].lstrip().startswith("exec ")
    return True
