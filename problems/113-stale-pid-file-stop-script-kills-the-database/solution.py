"""Stop a service by PID file without killing whatever reused its process id.

A stop script read a process id from a file and killed that process. After a
reboot the file was still there, but the number now belonged to the database, so
"restart the report service" stopped the database. Process ids are reused, so a
number alone does not identify a process. The fixed file also records when the
process started, and the script only kills a process if both values match.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


@dataclass(frozen=True)
class Process:
    pid: int
    name: str
    started_at: int  # seconds since epoch


@dataclass
class Host:
    """Stand-in for the operating system's process table."""
    processes: dict[int, Process] = field(default_factory=dict)

    def start(self, pid: int, name: str, started_at: int) -> Process:
        process = Process(pid, name, started_at)
        self.processes[pid] = process
        return process

    def find(self, pid: int) -> Process | None:
        return self.processes.get(pid)

    def kill(self, pid: int) -> None:
        del self.processes[pid]

    def reboot(self) -> None:
        """Every process is gone, but files on disk survive."""
        self.processes.clear()

    def running_names(self) -> list[str]:
        return sorted(process.name for process in self.processes.values())


class StopResult(Enum):
    STOPPED = "stopped"
    NOT_RUNNING = "not running"


def naive_write_pid_file(path: Path, process: Process) -> None:
    """Original file: only the number."""
    path.write_text(str(process.pid), encoding="utf-8")


def naive_stop(path: Path, host: Host) -> StopResult:
    """Original script: `kill $(cat service.pid)`."""
    if not path.exists():
        return StopResult.NOT_RUNNING
    pid = int(path.read_text(encoding="utf-8"))
    if host.find(pid) is None:
        return StopResult.NOT_RUNNING
    # Some process has this number, but nobody checks that it is ours.
    host.kill(pid)
    path.unlink()
    return StopResult.STOPPED


def write_pid_file(path: Path, process: Process) -> None:
    """Fixed file: the number plus the start time, which together are unique."""
    identity = {"pid": process.pid, "started_at": process.started_at}
    path.write_text(json.dumps(identity), encoding="utf-8")


def read_pid_file(path: Path) -> tuple[int, int] | None:
    """Return (pid, started_at), or None if the file is missing or unreadable."""
    try:
        identity = json.loads(path.read_text(encoding="utf-8"))
        return (int(identity["pid"]), int(identity["started_at"]))
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        # Includes old files with only a number: without a start time we cannot
        # prove that the process is ours, so we must not kill it.
        return None


def find_our_process(path: Path, host: Host) -> Process | None:
    """The running process that wrote this file, or None if it is gone."""
    identity = read_pid_file(path)
    if identity is None:
        return None
    pid, started_at = identity
    process = host.find(pid)
    if process is None or process.started_at != started_at:
        return None
    return process


def stop(path: Path, host: Host) -> StopResult:
    """Fixed script: kill only our own process, and clean up a stale file."""
    process = find_our_process(path, host)
    if process is not None:
        host.kill(process.pid)
    # Either we just stopped the service or the file describes a dead process.
    path.unlink(missing_ok=True)
    return StopResult.NOT_RUNNING if process is None else StopResult.STOPPED
