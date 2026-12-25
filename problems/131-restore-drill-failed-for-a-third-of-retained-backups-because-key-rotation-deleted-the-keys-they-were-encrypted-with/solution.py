"""Only delete an encryption key once no retained backup still needs it.

Nightly database backups are encrypted with the current data key; the key is
rotated every 30 days and backups are kept for 90 days. A cleanup job deleted
keys 30 days after they were rotated out ("nobody uses old keys"), so backups
that were 60-90 days old could no longer be decrypted: the restore drill found
a third of the retained backups useless. The fix lets the cleanup delete a key
only when no retained backup references it, and adds a check that every
retained backup's key still exists.
"""
from __future__ import annotations

from dataclasses import dataclass, field

KEY_ROTATION_DAYS = 30        # a new data key every 30 days
KEY_GRACE_DAYS = 30           # old rule: delete keys 30 days after rotation
BACKUP_RETENTION_DAYS = 90    # backups are kept this long


@dataclass
class Key:
    key_id: str
    created_day: int
    retired_day: int | None = None   # day it stopped being the current key


@dataclass
class Backup:
    day: int
    key_id: str


@dataclass
class BackupSystem:
    keys: dict[str, Key] = field(default_factory=dict)
    backups: list[Backup] = field(default_factory=list)
    current_key_id: str = ""
    keys_created: int = 0            # never reused, even after keys are deleted

    def rotate_key(self, today: int) -> None:
        """Start a new current key and retire the old one."""
        if self.current_key_id:
            self.keys[self.current_key_id].retired_day = today
        key_id = f"key-{self.keys_created}"
        self.keys_created += 1
        self.keys[key_id] = Key(key_id, created_day=today)
        self.current_key_id = key_id

    def take_backup(self, today: int) -> None:
        self.backups.append(Backup(today, self.current_key_id))

    def expire_backups(self, today: int) -> None:
        """Drop backups older than the retention period."""
        kept = []
        for backup in self.backups:
            if today - backup.day < BACKUP_RETENTION_DAYS:
                kept.append(backup)
        self.backups = kept


def naive_cleanup_keys(system: BackupSystem, today: int) -> None:
    """Original job: delete keys a fixed time after rotation, ignoring backups."""
    for key_id in list(system.keys):
        key = system.keys[key_id]
        if key.retired_day is not None and today - key.retired_day >= KEY_GRACE_DAYS:
            del system.keys[key_id]


def keys_in_use(system: BackupSystem) -> set[str]:
    """Every key some retained backup was encrypted with."""
    used = set()
    for backup in system.backups:
        used.add(backup.key_id)
    return used


def cleanup_keys(system: BackupSystem, today: int) -> None:
    """Delete retired keys only when no retained backup still references them."""
    used = keys_in_use(system)
    for key_id in list(system.keys):
        key = system.keys[key_id]
        if key.retired_day is None or key_id in used:
            continue
        if today - key.retired_day >= KEY_GRACE_DAYS:
            del system.keys[key_id]


def unrestorable_backups(system: BackupSystem) -> list[Backup]:
    """Retained backups whose key is gone. Alert if this is ever non-empty."""
    missing = []
    for backup in system.backups:
        if backup.key_id not in system.keys:
            missing.append(backup)
    return missing


def run_days(total_days: int, use_fix: bool) -> BackupSystem:
    """Simulate the nightly schedule: rotate, back up, expire, clean up keys."""
    system = BackupSystem()
    for today in range(total_days):
        if today % KEY_ROTATION_DAYS == 0:
            system.rotate_key(today)
        system.take_backup(today)
        system.expire_backups(today)
        # Clean up after expiring backups, so keys of expired backups can go.
        if use_fix:
            cleanup_keys(system, today)
        else:
            naive_cleanup_keys(system, today)
    return system
