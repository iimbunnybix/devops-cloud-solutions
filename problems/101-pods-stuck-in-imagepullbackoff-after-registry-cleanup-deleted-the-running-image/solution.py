"""Never let a registry cleanup delete an image that is still running.

A nightly job deleted container images older than 30 days, keeping the 10
newest per repository. A stable service that had not been deployed for 45
days was still running an image the job deleted. Nothing broke until nodes
were replaced: the new pods could not pull the image and sat in
ImagePullBackOff, and the "roll back" button pointed at deleted images too.
The fix protects every digest that is running anywhere, plus the last few
releases as rollback targets, matches images by digest rather than tag, and
deletes nothing when the list of running images cannot be fetched.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

MAX_AGE = timedelta(days=30)
KEEP_NEWEST = 10
ROLLBACK_DEPTH = 3   # previous releases that must stay pullable for rollback


@dataclass(frozen=True)
class Image:
    """One image manifest in the registry."""
    digest: str
    tag: str
    pushed_at: datetime


class InventoryUnavailable(Exception):
    """The list of running images could not be fetched from every cluster."""


def push_time(image: Image) -> datetime:
    """Sort key: when the image was pushed."""
    return image.pushed_at


def newest_digests(images: list[Image], count: int) -> set[str]:
    """Digests of the ``count`` most recently pushed images."""
    by_push_time = sorted(images, key=push_time, reverse=True)
    newest = set()
    for image in by_push_time[:count]:
        newest.add(image.digest)
    return newest


def naive_select_for_deletion(images: list[Image], now: datetime) -> list[Image]:
    """Original policy: older than 30 days and not among the 10 newest.

    It only looks at the registry, so it cannot know that an old image is
    exactly what production is running.
    """
    keep = newest_digests(images, KEEP_NEWEST)
    doomed = []
    for image in images:
        if image.digest not in keep and now - image.pushed_at > MAX_AGE:
            doomed.append(image)
    return doomed


def protected_digests(running_by_cluster: dict[str, set[str]] | None,
                      expected_clusters: set[str],
                      release_history: list[str]) -> set[str]:
    """Digests that must survive: running anywhere, or a recent rollback target.

    ``release_history`` lists deployed digests, oldest first.
    """
    # A missing cluster in the inventory looks exactly like "nothing runs
    # there", which would make every image deletable. Refuse instead.
    if running_by_cluster is None:
        raise InventoryUnavailable("no inventory at all")
    missing = expected_clusters - set(running_by_cluster)
    if missing:
        raise InventoryUnavailable(f"no inventory from clusters: {sorted(missing)}")
    protected: set[str] = set()
    for digests in running_by_cluster.values():
        protected.update(digests)
    # The current release plus ROLLBACK_DEPTH earlier ones.
    protected.update(release_history[-(ROLLBACK_DEPTH + 1):])
    return protected


def select_for_deletion(images: list[Image], now: datetime,
                        running_by_cluster: dict[str, set[str]] | None,
                        expected_clusters: set[str],
                        release_history: list[str]) -> list[Image]:
    """Fixed policy: the original age rule, minus anything protected.

    Matching is by digest, because tags move: "v1.4" or "latest" may point at
    a different manifest than the one a pod actually pulled.
    """
    protected = protected_digests(running_by_cluster, expected_clusters, release_history)
    doomed = []
    for image in naive_select_for_deletion(images, now):
        if image.digest not in protected:
            doomed.append(image)
    return doomed
