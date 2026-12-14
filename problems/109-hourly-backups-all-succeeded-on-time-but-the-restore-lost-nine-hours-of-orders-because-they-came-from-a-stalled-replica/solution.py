"""Judge backups by how old their DATA is, not by when the backup job finished.

Hourly database backups were taken from a read replica to keep load off the
primary. The replica's replay stalled, but every backup still finished on
time, so the "last backup < 1 hour old" check stayed green. When the primary's
disk died, the newest backup only held data from nine hours earlier.

This module records the replica's replay position (`data_as_of`) in every
backup, refuses to back up from a replica that lags more than an allowed
amount (falling back to another replica or the primary), and checks the
recovery point objective (RPO) against `data_as_of`.
"""
from __future__ import annotations

from dataclasses import dataclass

SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
# The business accepts losing at most one hour of orders.
RPO_SECONDS = 1 * SECONDS_PER_HOUR
# A source this far behind would by itself eat a large share of the RPO.
MAX_SOURCE_LAG_SECONDS = 5 * SECONDS_PER_MINUTE


@dataclass(frozen=True)
class DatabaseNode:
    """A database the backup job can read from.

    `last_replayed_at` is the commit time of the newest transaction this node
    has applied. On the primary it is always "now".
    """

    name: str
    last_replayed_at: float
    is_primary: bool = False


@dataclass(frozen=True)
class Backup:
    """One finished backup and what it actually contains."""

    source: str
    finished_at: float
    data_as_of: float


def replication_lag(node: DatabaseNode, now: float) -> float:
    """Seconds of committed data this node has not applied yet."""
    return max(0.0, now - node.last_replayed_at)


def take_backup(node: DatabaseNode, finished_at: float) -> Backup:
    """Snapshot `node`; the snapshot holds only what the node had replayed."""
    return Backup(node.name, finished_at, node.last_replayed_at)


def naive_choose_source(nodes: list[DatabaseNode]) -> DatabaseNode:
    """Original job: always the first replica in the config, whatever its state."""
    for node in nodes:
        if not node.is_primary:
            return node
    return nodes[0]


def naive_backup_is_fresh(backup: Backup, now: float, rpo_seconds: float = RPO_SECONDS) -> bool:
    """Original check: the backup JOB ran recently. Says nothing about the data."""
    return now - backup.finished_at <= rpo_seconds


def choose_backup_source(nodes: list[DatabaseNode], now: float,
                         max_lag_seconds: float = MAX_SOURCE_LAG_SECONDS) -> DatabaseNode:
    """Pick the least-lagged replica within `max_lag_seconds`, else the primary.

    Replicas are preferred to keep backup I/O off the primary, but a replica
    that is far behind would produce a backup that is stale on arrival.
    """
    best_replica: DatabaseNode | None = None
    for node in nodes:
        if node.is_primary:
            continue
        if replication_lag(node, now) > max_lag_seconds:
            continue
        if best_replica is None or node.last_replayed_at > best_replica.last_replayed_at:
            best_replica = node
    if best_replica is not None:
        return best_replica
    for node in nodes:
        if node.is_primary:
            return node
    raise RuntimeError("no replica within the lag limit and no primary to fall back to")


def backup_is_fresh(backup: Backup, now: float, rpo_seconds: float = RPO_SECONDS) -> bool:
    """True if restoring this backup now would lose at most `rpo_seconds` of data."""
    return now - backup.data_as_of <= rpo_seconds


def data_lost_on_restore(backup: Backup, failure_time: float) -> float:
    """Seconds of committed transactions missing after restoring `backup`."""
    return failure_time - backup.data_as_of
