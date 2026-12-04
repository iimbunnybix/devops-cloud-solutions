# 090 · A pricing hotfix vanished from production 3 minutes after it was deployed

## Problem
The storefront deploys straight from `main`: every merge starts a pipeline
(build, tests, deploy), and several pipelines can run at the same time.

Commit `a1` (CI build 41) was merged at minute 0. Two minutes later the
hotfix `b2` (build 42), which corrected a wrong discount on a sale banner,
was merged. `b2`'s pipeline was quick and deployed at minute 11. `a1`'s test
stage hit a flaky test and retried, so it deployed at minute 14, overwriting
production with build 41. Both pipelines were green. The wrong discount was
back on the site, and nobody noticed until support tickets arrived, because
every dashboard said "latest deploy succeeded".

`solution.py` reproduces this with scripted step durations: the naive
deploy step leaves production on build 41 and reports success for both.

## Root cause
The deploy step was an **unconditional write**: "set production to the
build this pipeline produced". With concurrent pipelines, the order in which
they *finish* is not the order of the commits, so the last writer wins and
a slow pipeline for older code silently undoes newer code. It is the classic
lost-update problem, with a deploy target instead of a database row.

## Solution
1. **Monotonic build sequence.** Every build from `main` carries the CI
   build number, which only grows. Comparing builds no longer depends on
   timestamps or on which pipeline happens to finish first.
2. **Refuse older builds.** `plan_deploy` reads what is running and marks
   the deploy stale when its sequence is lower. `safe_deploy` then returns
   `skipped-stale` instead of deploying, so the pipeline shows that it did
   nothing rather than a misleading success.
3. **Compare-and-set on the deployed version.** The store keeps a revision
   that changes on every write (like an etag or a Kubernetes
   `resourceVersion`). The write only succeeds if the revision is still the
   one that was read; otherwise another deploy landed in between, and
   `safe_deploy` reads again and re-checks, because that deploy may be newer.
4. **Rollback is explicit.** Going back to an older build needs
   `allow_rollback=True`, so a real rollback still works and is visible as a
   deliberate action.

In the incident scenario the fixed step deploys build 42 at minute 11 and
skips build 41 at minute 14; production stays on the hotfix.

## Trade-offs
- The sequence must come from one place (the CI build number of the main
  branch). Builds from different branches or a re-run of an old pipeline
  need a rule; here a re-run of an older build is skipped, which is what you
  want for "deploy latest main".
- Skipping is only right when every newer build contains the older commit,
  which holds for a linear `main`. For independent services or cherry-picks,
  compare per service and per branch.
- An alternative is to serialise deploys (one deploy at a time per
  environment, as with GitHub Actions `concurrency` groups
  or GitLab resource groups). That also helps, but it orders deploys by
  when they reach the deploy job, not by commit, so a manual re-run of an
  old pipeline still ships old code unless the newest-wins check exists too.
- The compare-and-set needs a store that supports it (a database row, a Git
  commit in a GitOps repo, a Kubernetes object with `resourceVersion`).

## Run
```bash
python -m unittest -v test_solution.py
```
