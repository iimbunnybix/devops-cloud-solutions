"""A mirror job that refuses to copy an empty disk over a good backup.

A nightly job made the backup folder an exact copy of the data folder and
removed files that no longer existed in the source. After a reboot the data
disk was not mounted, so the data folder was empty, and the job removed every
file from the backup. This version first checks that the source is really the
data disk, plans all changes, and stops if it would delete too many files.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

# This file lives on the data disk itself, so it disappears when the disk is not mounted.
MARKER_NAME = ".this-is-the-data-disk"
# Deleting more than this share of the backup in one night is suspicious.
MAX_DELETE_SHARE = 0.20


class SourceNotReady(Exception):
    """The source folder is not the data disk, so nothing was changed."""


class TooManyDeletions(Exception):
    """The job would delete an unusual number of files, so nothing was changed."""


@dataclass(frozen=True)
class MirrorPlan:
    """What has to happen to make the backup equal to the source."""
    to_copy: list[Path]
    to_delete: list[Path]


def list_files(folder: Path) -> set[Path]:
    """All files below a folder, as paths relative to it."""
    files = set()
    for path in folder.rglob("*"):
        if path.is_file():
            files.add(path.relative_to(folder))
    return files


def is_same_file(source_file: Path, backup_file: Path) -> bool:
    """True if the backup already has this exact content."""
    return backup_file.is_file() and source_file.read_bytes() == backup_file.read_bytes()


def plan_mirror(source: Path, backup: Path) -> MirrorPlan:
    """Compare both folders without changing anything."""
    source_files = list_files(source)
    to_copy = []
    for name in sorted(source_files):
        if not is_same_file(source / name, backup / name):
            to_copy.append(name)
    to_delete = sorted(list_files(backup) - source_files)
    return MirrorPlan(to_copy, to_delete)


def apply_plan(plan: MirrorPlan, source: Path, backup: Path) -> None:
    """Copy first, delete last, so a crash in between leaves too many files, never too few."""
    for name in plan.to_copy:
        target = backup / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    for name in plan.to_delete:
        (backup / name).unlink()


def naive_mirror(source: Path, backup: Path) -> None:
    """Original job: whatever is missing in the source is deleted from the backup."""
    apply_plan(plan_mirror(source, backup), source, backup)


def check_source(source: Path) -> None:
    """Stop unless the marker file proves that the data disk is mounted here."""
    if not (source / MARKER_NAME).is_file():
        raise SourceNotReady(f"{MARKER_NAME} not found in {source}, is the disk mounted?")


def check_deletions(plan: MirrorPlan, backup_file_count: int, max_delete_share: float) -> None:
    """Stop if the plan removes an unusually large part of the backup."""
    if len(plan.to_delete) > backup_file_count * max_delete_share:
        raise TooManyDeletions(f"would delete {len(plan.to_delete)} of {backup_file_count} files")


def safe_mirror(source: Path, backup: Path, max_delete_share: float = MAX_DELETE_SHARE) -> MirrorPlan:
    """Fixed job: run every check before the first change, then mirror as before."""
    check_source(source)
    plan = plan_mirror(source, backup)
    check_deletions(plan, len(list_files(backup)), max_delete_share)
    apply_plan(plan, source, backup)
    return plan
