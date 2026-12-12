"""Make a provisioning script safe to re-run by reconciling, not blindly creating.

The environment script called "create load balancer" and "create DNS record"
for every resource on every run. When a call timed out after the cloud had
already created the resource, the operator re-ran the script, and every re-run
created another full set: duplicate load balancers billed by the hour and
duplicate DNS records answering with different addresses.

The fix tags each resource with its stack and a stable logical name, looks up
what already exists by those tags, creates only what is missing, and reports
(but does not touch) resources whose settings have drifted or that already
exist more than once.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

STACK_TAG = "stack"
LOGICAL_ID_TAG = "logical-id"


class CloudTimeout(Exception):
    """The client gave up waiting; the cloud may or may not have done the work."""


@dataclass(frozen=True)
class DesiredResource:
    """One resource the script wants to exist."""

    logical_id: str          # stable name inside the stack, e.g. "web-lb"
    kind: str                # "load_balancer" or "dns_record"
    settings: tuple[tuple[str, str], ...]


@dataclass
class CloudResource:
    """A resource as the cloud stores it."""

    resource_id: str
    kind: str
    settings: tuple[tuple[str, str], ...]
    tags: dict[str, str]


@dataclass
class FakeCloud:
    """In-memory cloud API. `timeouts_left` makes the next creates time out
    *after* the resource was created, like a slow real API."""

    resources: list[CloudResource] = field(default_factory=list)
    timeouts_left: int = 0
    create_calls: int = 0

    def create(self, kind: str, settings: tuple[tuple[str, str], ...],
               tags: dict[str, str]) -> str:
        """Create a resource and return its id (or time out after creating it)."""
        self.create_calls += 1
        resource_id = f"{kind}-{len(self.resources) + 1:04d}"
        self.resources.append(CloudResource(resource_id, kind, settings, dict(tags)))
        if self.timeouts_left > 0:
            self.timeouts_left -= 1
            raise CloudTimeout(f"timed out creating {kind}")
        return resource_id

    def find_by_tags(self, tags: dict[str, str]) -> list[CloudResource]:
        """All resources carrying every given tag."""
        matches = []
        for resource in self.resources:
            if all(resource.tags.get(key) == value for key, value in tags.items()):
                matches.append(resource)
        return matches

    def count(self, kind: str) -> int:
        """How many resources of this kind exist (and are being billed)."""
        return sum(1 for resource in self.resources if resource.kind == kind)


def naive_provision(cloud: FakeCloud, desired: list[DesiredResource]) -> None:
    """Original script: create everything, every run, with no tags."""
    for resource in desired:
        cloud.create(resource.kind, resource.settings, tags={})


@dataclass
class ReconcileReport:
    """What one reconcile run did and what needs a human."""

    created: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    drifted: list[str] = field(default_factory=list)
    duplicated: list[str] = field(default_factory=list)


def ownership_tags(stack: str, logical_id: str) -> dict[str, str]:
    """Tags that identify a resource as 'this stack's <logical_id>'."""
    return {STACK_TAG: stack, LOGICAL_ID_TAG: logical_id}


def reconcile_one(cloud: FakeCloud, stack: str, resource: DesiredResource,
                  report: ReconcileReport) -> None:
    """Bring one desired resource into existence exactly once."""
    tags = ownership_tags(stack, resource.logical_id)
    existing = cloud.find_by_tags(tags)
    if len(existing) > 1:
        # Deleting the "extra" one automatically could remove the one taking
        # traffic, so a human decides.
        report.duplicated.append(resource.logical_id)
    elif len(existing) == 1:
        current = existing[0]
        if current.kind == resource.kind and current.settings == resource.settings:
            report.unchanged.append(resource.logical_id)
        else:
            report.drifted.append(resource.logical_id)
    else:
        # The tags go on in the same call that creates the resource, so even
        # if this call times out the next run can find what it made.
        cloud.create(resource.kind, resource.settings, tags)
        report.created.append(resource.logical_id)


def reconcile(cloud: FakeCloud, stack: str,
              desired: list[DesiredResource]) -> ReconcileReport:
    """Fixed script: safe to run any number of times.

    A timeout stops the run; running it again picks up where it left off.
    """
    report = ReconcileReport()
    for resource in desired:
        reconcile_one(cloud, stack, resource, report)
    return report


def run_until_success(provision: Callable[[], object], max_attempts: int) -> int:
    """What the operator did: re-run the script after every timeout.

    Returns the number of attempts it took.
    """
    for attempt in range(1, max_attempts + 1):
        try:
            provision()
            return attempt
        except CloudTimeout:
            continue
    raise RuntimeError("provisioning never completed")
