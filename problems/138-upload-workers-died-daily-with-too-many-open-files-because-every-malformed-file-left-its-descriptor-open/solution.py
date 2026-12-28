"""Close file descriptors on the error path, and alert before the limit is hit.

The report-import worker opened each uploaded CSV, parsed it and closed it,
but the close was on the success path only. A malformed upload raised during
parsing and left its descriptor open. About one upload in fifty was malformed,
so each worker leaked steadily until it reached its open-files limit (1024)
and failed every operation with "Too many open files", including accepting
new connections. Nothing alerted until the restarts started.

The fix closes the descriptor in a ``finally`` block (what ``with open(...)``
does) and adds a check that alerts when descriptor usage passes a share of the
limit, so a future leak pages someone hours before it takes a worker down.
"""
from __future__ import annotations

from typing import Callable

DEFAULT_OPEN_FILES_LIMIT = 1024     # a common default soft limit (ulimit -n)
FD_USAGE_ALERT_SHARE = 0.80


class TooManyOpenFiles(OSError):
    """Stand-in for OSError(EMFILE)."""


class MalformedUpload(ValueError):
    """The uploaded file is not a valid report."""


class FakeFileTable:
    """A process's descriptor table: open files count against a hard limit."""

    def __init__(self, files: dict[str, str], limit: int = DEFAULT_OPEN_FILES_LIMIT) -> None:
        self._files = files
        self.limit = limit
        self._open: dict[int, str] = {}
        self._next_fd = 3   # 0, 1 and 2 are stdin, stdout and stderr

    def open(self, path: str) -> int:
        """Return a new descriptor, or fail like the kernel does when the table is full."""
        if len(self._open) >= self.limit:
            raise TooManyOpenFiles(f"cannot open {path}: too many open files")
        fd = self._next_fd
        self._next_fd += 1
        self._open[fd] = path
        return fd

    def read(self, fd: int) -> str:
        return self._files[self._open[fd]]

    def close(self, fd: int) -> None:
        del self._open[fd]

    @property
    def open_count(self) -> int:
        return len(self._open)


Parser = Callable[[str], list[list[str]]]


def parse_report(text: str) -> list[list[str]]:
    """Split a tiny CSV; every row must have the same number of fields as the header."""
    rows = [line.split(",") for line in text.strip().splitlines()]
    if not rows:
        raise MalformedUpload("empty report")
    for row in rows:
        if len(row) != len(rows[0]):
            raise MalformedUpload("ragged row")
    return rows


def naive_import(table: FakeFileTable, path: str, parser: Parser = parse_report) -> int:
    """Original import: the descriptor is closed only if parsing succeeds."""
    fd = table.open(path)
    rows = parser(table.read(fd))
    table.close(fd)
    return len(rows)


def safe_import(table: FakeFileTable, path: str, parser: Parser = parse_report) -> int:
    """Import that always releases its descriptor, whatever the parser does."""
    fd = table.open(path)
    try:
        rows = parser(table.read(fd))
    finally:
        # Runs on success, on MalformedUpload and on any unexpected exception.
        table.close(fd)
    return len(rows)


def fd_usage_alert(open_count: int, limit: int, share: float = FD_USAGE_ALERT_SHARE) -> str | None:
    """An alert message once descriptor usage reaches ``share`` of the limit."""
    if limit <= 0:
        raise ValueError("limit must be positive")
    usage = open_count / limit
    if usage >= share:
        return f"open files at {usage:.0%} of limit ({open_count}/{limit})"
    return None
