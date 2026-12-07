"""Stop a cleanup script from deleting production because of the current kube context.

A script that deletes stale preview namespaces acted on whatever cluster the
shell's current kube context pointed at. An engineer had switched to the
production context earlier for a debug session, ran the "harmless" cleanup,
and it deleted every production namespace older than a week.

``guarded_cleanup`` makes the target explicit and checks it before touching
anything: the caller must name the environment, the live cluster identity
(cluster name and cloud account, not the context's name) must match it, the
default is a dry run, protected environments need a typed confirmation, and a
run that would delete more than a cap is refused as a whole.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

STALE_AFTER = timedelta(days=7)
# Namespaces every cluster has; the script must never delete them.
SYSTEM_NAMESPACES = {"default", "kube-system", "kube-public", "kube-node-lease"}
# A normal nightly run deletes a handful of previews. Far more than that means
# the selector or the target is wrong, so stop and let a human look.
DEFAULT_MAX_DELETIONS = 10


@dataclass(frozen=True)
class ClusterIdentity:
    """Who a cluster really is, as reported by the cluster and the cloud API."""
    cluster_name: str
    account_id: str


# What each environment's cluster must report. Kept in code review, not in
# anyone's kubeconfig, so a renamed or mislabelled context cannot fool it.
EXPECTED_IDENTITIES = {
    "preview": ClusterIdentity("preview-eu1", "acct-preview-0001"),
    "staging": ClusterIdentity("staging-eu1", "acct-staging-0002"),
    "production": ClusterIdentity("prod-eu1", "acct-prod-0003"),
}
PROTECTED_ENVIRONMENTS = {"staging", "production"}


class CleanupRefused(Exception):
    """The guard stopped the run before anything was deleted."""


@dataclass
class Namespace:
    name: str
    created_at: datetime


@dataclass
class FakeCluster:
    """A cluster with namespaces that can be listed and deleted."""
    identity: ClusterIdentity
    namespaces: dict[str, Namespace] = field(default_factory=dict)

    def live_identity(self) -> ClusterIdentity:
        """In real life: the cluster's own name plus the cloud caller identity."""
        return self.identity

    def delete_namespace(self, name: str) -> None:
        del self.namespaces[name]


@dataclass
class FakeKubeConfig:
    """Named contexts pointing at clusters, plus the 'current' one a shell uses."""
    contexts: dict[str, FakeCluster]
    current_context: str

    def use_context(self, name: str) -> None:
        self.current_context = name

    def current_cluster(self) -> FakeCluster:
        return self.contexts[self.current_context]


@dataclass(frozen=True)
class CleanupRequest:
    """What the caller asks for. There is no default target on purpose."""
    target_environment: str
    dry_run: bool = True
    confirmation: str | None = None
    max_deletions: int = DEFAULT_MAX_DELETIONS

    def __post_init__(self) -> None:
        if not self.target_environment:
            raise CleanupRefused("target environment must be given explicitly")


@dataclass
class CleanupReport:
    environment: str
    planned: list[str]
    deleted: list[str]


def find_stale_namespaces(cluster: FakeCluster, now: datetime) -> list[str]:
    """Non-system namespaces older than STALE_AFTER, sorted by name."""
    stale: list[str] = []
    for namespace in cluster.namespaces.values():
        if namespace.name in SYSTEM_NAMESPACES:
            continue
        if now - namespace.created_at > STALE_AFTER:
            stale.append(namespace.name)
    return sorted(stale)


def naive_cleanup(kubeconfig: FakeKubeConfig, now: datetime) -> list[str]:
    """The original script: delete stale namespaces in the CURRENT context."""
    cluster = kubeconfig.current_cluster()
    stale = find_stale_namespaces(cluster, now)
    for name in stale:
        cluster.delete_namespace(name)
    return stale


def required_confirmation(identity: ClusterIdentity, count: int) -> str:
    """The exact text a human must type to delete in a protected environment.

    WHY: including the cluster name and the count makes the person read what
    is about to happen; a yes/no prompt is answered by reflex.
    """
    return f"delete {count} namespaces in {identity.cluster_name}"


def verify_target(cluster: FakeCluster, environment: str) -> ClusterIdentity:
    """Refuse unless the live cluster is the one registered for ``environment``."""
    if environment not in EXPECTED_IDENTITIES:
        raise CleanupRefused(f"unknown environment {environment!r}")
    expected = EXPECTED_IDENTITIES[environment]
    live = cluster.live_identity()
    # WHY: compare what the cluster reports, not the context name; a context
    # called "preview" can point at any cluster.
    if live != expected:
        raise CleanupRefused(
            f"target is {environment!r} ({expected.cluster_name}/{expected.account_id}) "
            f"but connected to {live.cluster_name}/{live.account_id}")
    return live


def check_deletion_allowed(request: CleanupRequest, identity: ClusterIdentity,
                           planned: list[str]) -> None:
    """Refuse a real run that is too large or lacks a protected-env confirmation."""
    if len(planned) > request.max_deletions:
        # WHY: refuse the whole run; deleting "only the first 10" of the wrong
        # set is still an outage.
        raise CleanupRefused(
            f"{len(planned)} deletions planned, cap is {request.max_deletions}")
    if request.target_environment in PROTECTED_ENVIRONMENTS:
        expected_text = required_confirmation(identity, len(planned))
        if request.confirmation != expected_text:
            raise CleanupRefused(f"protected environment: type {expected_text!r}")


def guarded_cleanup(kubeconfig: FakeKubeConfig, request: CleanupRequest,
                    now: datetime) -> CleanupReport:
    """Plan, check every guard, and only then delete. Dry run unless told otherwise."""
    cluster = kubeconfig.current_cluster()
    identity = verify_target(cluster, request.target_environment)
    planned = find_stale_namespaces(cluster, now)
    report = CleanupReport(request.target_environment, planned, deleted=[])
    if request.dry_run:
        return report
    check_deletion_allowed(request, identity, planned)
    for name in planned:
        cluster.delete_namespace(name)
        report.deleted.append(name)
    return report
