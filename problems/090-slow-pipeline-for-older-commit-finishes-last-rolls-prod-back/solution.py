"""Stop a slow pipeline for an older commit from rolling production back.

Two commits were merged a few minutes apart and each started its own
pipeline. The older commit's pipeline hit a slow test retry and finished
last, so its deploy step overwrote production with the older build and
silently removed the newer commit's fix. "Last deploy wins" is not the same
as "newest code wins".

The fix gives every build a monotonic sequence number and makes the deploy
step a compare-and-set on the deployed version: a build older than what is
running is refused (reported as skipped), a concurrent change is detected by
a revision check and re-evaluated, and going back to an older build needs an
explicit rollback flag.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_CAS_ATTEMPTS = 5

RESULT_DEPLOYED = "deployed"
RESULT_SKIPPED_STALE = "skipped-stale"
RESULT_CONFLICT = "conflict"


@dataclass(frozen=True)
class Build:
    """A build artifact; the CI build number increases with every main-branch build."""

    sequence: int
    commit: str


@dataclass(frozen=True)
class Pipeline:
    """One pipeline run: when it started and how long each step took (minutes)."""

    build: Build
    started_at_minute: int
    step_minutes: tuple[int, ...]

    def deploy_minute(self) -> int:
        """The deploy step runs when every earlier step has finished."""
        return self.started_at_minute + sum(self.step_minutes)


class DeployedVersionStore:
    """What production runs, plus a revision bumped on every change (like an etag)."""

    def __init__(self, initial: Build) -> None:
        self.current = initial
        self.revision = 0
        self.history: list[Build] = [initial]

    def read(self) -> tuple[Build, int]:
        """Return the running build and the revision it was read at."""
        return self.current, self.revision

    def overwrite(self, build: Build) -> None:
        """Unconditional write, as the original deploy script did."""
        self._set(build)

    def compare_and_set(self, expected_revision: int, build: Build) -> bool:
        """Write only if nobody changed production since `expected_revision`."""
        if self.revision != expected_revision:
            return False
        self._set(build)
        return True

    def _set(self, build: Build) -> None:
        self.current = build
        self.revision += 1
        self.history.append(build)


def naive_deploy(store: DeployedVersionStore, build: Build) -> str:
    """Original deploy step: whatever finishes last is what runs."""
    store.overwrite(build)
    return RESULT_DEPLOYED


@dataclass(frozen=True)
class DeployPlan:
    """The decision made from one read of the store."""

    build: Build
    expected_revision: int
    stale: bool


def plan_deploy(store: DeployedVersionStore, build: Build,
                allow_rollback: bool = False) -> DeployPlan:
    """Read production and decide whether `build` may replace it."""
    running, revision = store.read()
    # Re-deploying the same build is harmless; only strictly older builds
    # are refused, unless someone explicitly asked for a rollback.
    stale = build.sequence < running.sequence and not allow_rollback
    return DeployPlan(build, revision, stale)


def apply_plan(store: DeployedVersionStore, plan: DeployPlan) -> str:
    """Carry out a plan; a changed revision means the plan is out of date."""
    if plan.stale:
        return RESULT_SKIPPED_STALE
    if store.compare_and_set(plan.expected_revision, plan.build):
        return RESULT_DEPLOYED
    return RESULT_CONFLICT


def safe_deploy(store: DeployedVersionStore, build: Build,
                allow_rollback: bool = False) -> str:
    """Fixed deploy step: never replace a newer build unless asked to roll back."""
    for _ in range(MAX_CAS_ATTEMPTS):
        plan = plan_deploy(store, build, allow_rollback)
        result = apply_plan(store, plan)
        # A conflict means another deploy landed between our read and our
        # write; read again and re-check, because it may be newer than us.
        if result != RESULT_CONFLICT:
            return result
    return RESULT_CONFLICT


def run_pipelines(store: DeployedVersionStore, pipelines: list[Pipeline],
                  deploy_step=safe_deploy) -> dict[str, str]:
    """Run each pipeline's deploy step in the order the pipelines finish.

    Returns the deploy result per commit.
    """
    by_finish = sorted(pipelines, key=Pipeline.deploy_minute)
    results: dict[str, str] = {}
    for pipeline in by_finish:
        results[pipeline.build.commit] = deploy_step(store, pipeline.build)
    return results


def incident_pipelines() -> list[Pipeline]:
    """The incident: commit a1 merged first, but its tests needed a retry."""
    older = Pipeline(Build(41, "a1"), started_at_minute=0,
                     step_minutes=(3, 9, 2))   # build, tests incl. retry, deploy prep
    newer = Pipeline(Build(42, "b2"), started_at_minute=2,
                     step_minutes=(3, 4, 2))
    return [older, newer]
