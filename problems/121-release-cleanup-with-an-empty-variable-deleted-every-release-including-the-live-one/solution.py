"""Delete one old release directory without ever widening to the whole release root.

The nightly cleanup job built its target as RELEASES_ROOT + "/" + OLD_RELEASE and
removed everything inside it. In one environment OLD_RELEASE was never set, so the
target collapsed to the release root itself and the job wiped every release,
including the one the live `current` symlink pointed at. This version fails fast on
missing config, accepts only names that look like a release, requires the resolved
path to be a direct child of the root, refuses the live release, and dry-runs first.
"""
from __future__ import annotations

import os
import re
import shutil
from collections.abc import Mapping

ROOT_SETTING = "RELEASES_ROOT"
RELEASE_SETTING = "OLD_RELEASE"
# Name of the symlink the web server follows to find the live release.
LIVE_LINK_NAME = "current"
# Releases are named like release-20261218-0930 by the deploy tool.
RELEASE_NAME_PATTERN = re.compile(r"^release-\d{8}-\d{4}$")


class UnsafeCleanupError(Exception):
    """Raised when a cleanup request cannot be proven to touch only one old release."""


def naive_cleanup(environ: Mapping[str, str]) -> list[str]:
    """Original job: `rm -rf "$RELEASES_ROOT/$OLD_RELEASE"/*`.

    An unset OLD_RELEASE becomes "", the join ends in "/", and the job empties
    the release root. Returns the paths it removed.
    """
    target = os.path.join(environ.get(ROOT_SETTING, ""), environ.get(RELEASE_SETTING, ""))
    removed: list[str] = []
    for entry in sorted(os.listdir(target)):
        path = os.path.join(target, entry)
        _remove_path(path)
        removed.append(path)
    return removed


def _remove_path(path: str) -> None:
    """Remove a file, symlink or directory tree."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def require_setting(environ: Mapping[str, str], name: str) -> str:
    """Return a setting's value, or stop if it is missing or blank.

    An empty value is the exact failure from the incident, so it must never be
    treated as "nothing to append".
    """
    value = environ.get(name, "").strip()
    if not value:
        raise UnsafeCleanupError(f"{name} is missing or empty; refusing to delete anything")
    return value


def validate_release_name(name: str) -> None:
    """Accept only names the deploy tool produces; this also rules out "..", "/" and "*"."""
    if not RELEASE_NAME_PATTERN.fullmatch(name):
        raise UnsafeCleanupError(f"{name!r} does not look like a release name")


def resolve_release_path(releases_root: str, release_name: str) -> str:
    """Resolve the release directory and prove it sits directly inside the root.

    realpath follows symlinks, so a release entry that is a link to somewhere
    else (or a root that moved) is caught here rather than after deletion.
    """
    real_root = os.path.realpath(releases_root)
    real_target = os.path.realpath(os.path.join(real_root, release_name))
    if os.path.dirname(real_target) != real_root:
        raise UnsafeCleanupError(f"{real_target} is not directly inside {real_root}")
    if not os.path.isdir(real_target):
        raise UnsafeCleanupError(f"{real_target} is not an existing release directory")
    return real_target


def live_release_path(releases_root: str) -> str | None:
    """Return the resolved directory the live symlink points at, if there is one."""
    link = os.path.join(releases_root, LIVE_LINK_NAME)
    if not os.path.islink(link):
        return None
    return os.path.realpath(link)


def plan_cleanup(environ: Mapping[str, str]) -> str:
    """Work out the single directory to delete, raising if any check fails."""
    releases_root = require_setting(environ, ROOT_SETTING)
    release_name = require_setting(environ, RELEASE_SETTING)
    validate_release_name(release_name)
    target = resolve_release_path(releases_root, release_name)
    if target == live_release_path(releases_root):
        raise UnsafeCleanupError(f"{release_name} is the live release; refusing to delete it")
    return target


def safe_cleanup(environ: Mapping[str, str], dry_run: bool = True) -> list[str]:
    """Delete one old release. Dry run by default: report what would go, delete nothing.

    The return value is always the list of paths that are (or would be) removed,
    so the job log shows exactly what happened.
    """
    target = plan_cleanup(environ)
    if not dry_run:
        shutil.rmtree(target)
    return [target]
