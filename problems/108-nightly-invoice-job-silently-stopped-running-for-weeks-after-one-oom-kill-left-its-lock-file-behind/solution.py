"""A lock file left behind by a killed job blocked every later run, silently.

The nightly invoicing cron job created /var/run/invoicing.lock, ran, and
deleted the lock at the end; a run that found the lock exited quietly with
"previous run still active". One night the kernel OOM-killed the job, so the
delete never ran. Every later night saw the lock and exited 0, and no invoices
were sent for weeks. The fix writes the owner's host, PID and start time into
the lock, treats a lock as stale if its process is gone or it is older than
the job's maximum runtime, and reports a skipped run as a failure.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

LOCK_PATH = "/var/run/invoicing.lock"
MAX_RUNTIME_SECONDS = 6 * 60 * 60
SECONDS_PER_DAY = 24 * 60 * 60

RAN = "ran"
SKIPPED = "skipped"
KILLED = "killed"


class FakeHost:
    """One machine: a file system, its live processes and a clock."""

    def __init__(self, name: str):
        self.name = name
        self.files: dict[str, str] = {}
        self.live_pids: set[int] = set()
        self.now = 0.0
        self.next_pid = 1000

    def start_process(self) -> int:
        self.next_pid += 1
        self.live_pids.add(self.next_pid)
        return self.next_pid

    def end_process(self, pid: int) -> None:
        """Process exit, whether normal or killed by the kernel."""
        self.live_pids.discard(pid)

    def create_exclusive(self, path: str, content: str) -> bool:
        """Like open(O_CREAT | O_EXCL): fails if the file already exists."""
        if path in self.files:
            return False
        self.files[path] = content
        return True


def naive_run(host: FakeHost, work, killed: bool = False) -> str:
    """Original wrapper: an existing lock file means another run is active."""
    pid = host.start_process()
    if not host.create_exclusive(LOCK_PATH, "locked"):
        host.end_process(pid)
        return SKIPPED   # exits 0, so cron and monitoring see success
    if killed:
        # The OOM killer sends SIGKILL: no cleanup code runs.
        host.end_process(pid)
        return KILLED
    work()
    del host.files[LOCK_PATH]
    host.end_process(pid)
    return RAN


def lock_content(host: FakeHost, pid: int) -> str:
    """What the fixed wrapper records about the lock's owner."""
    return json.dumps({"host": host.name, "pid": pid, "started_at": host.now})


def lock_is_stale(host: FakeHost, content: str) -> bool:
    """A lock is stale if its owner is provably gone or it has outlived any real run."""
    try:
        owner = json.loads(content)
        started_at = float(owner["started_at"])
    except (ValueError, KeyError, TypeError):
        # Unreadable lock (e.g. from the old wrapper): we cannot prove it is dead,
        # so keep it; the skipped run's non-zero exit brings in a human.
        return False
    if host.now - started_at > MAX_RUNTIME_SECONDS:
        return True
    # We can only check the process table of our own host.
    return owner.get("host") == host.name and owner.get("pid") not in host.live_pids


def acquire_lock(host: FakeHost, pid: int) -> bool:
    """Take the lock, replacing it once if it is stale."""
    if host.create_exclusive(LOCK_PATH, lock_content(host, pid)):
        return True
    if not lock_is_stale(host, host.files[LOCK_PATH]):
        return False
    del host.files[LOCK_PATH]
    return host.create_exclusive(LOCK_PATH, lock_content(host, pid))


@dataclass
class RunReport:
    outcome: str
    exit_code: int


def safe_run(host: FakeHost, work, killed: bool = False) -> RunReport:
    """Fixed wrapper: recover stale locks and make a skipped run visible."""
    pid = host.start_process()
    if not acquire_lock(host, pid):
        host.end_process(pid)
        # Non-zero exit so the dead man's switch / cron monitor notices.
        return RunReport(SKIPPED, exit_code=75)
    if killed:
        host.end_process(pid)
        return RunReport(KILLED, exit_code=137)
    work()
    del host.files[LOCK_PATH]
    host.end_process(pid)
    return RunReport(RAN, exit_code=0)


def nights_with_invoices(run_wrapper, nights: int, oom_night: int) -> int:
    """Run the job once a night; it is OOM-killed on `oom_night`. Count nights that sent invoices."""
    host = FakeHost("batch-1")
    sent = []
    for night in range(nights):
        host.now = night * SECONDS_PER_DAY
        run_wrapper(host, lambda: sent.append(night), killed=(night == oom_night))
    return len(sent)
