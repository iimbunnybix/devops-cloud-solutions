# 148 · Broken release was rolled out to every pod because the smoke test through the load balancer got 200s from the old pods

## Problem
The cart API of an online shop runs on 10 pods behind a load balancer. The
deploy pipeline does a rolling update: it starts the first new pod, runs a
post-deploy smoke test, and if the test passes replaces the other pods. The
smoke test sent 5 requests to `https://shop.example/api/cart` through the
load balancer and passed if all 5 returned HTTP 200.

One release had a bug that made every cart request on the new version fail
with a 500. The smoke test passed anyway, the pipeline marked the release
good and finished the rollout. Once the last old pod was gone, every
customer got an error when adding to the cart, and checkout revenue
stopped until the release was rolled back by hand.

In the simulation (1 new pod out of 10, the load balancer picking a ready
pod at random with a fixed seed) the old smoke test passes the broken
release in **604 of 1,000** runs, each time followed by a full rollout to
all 10 pods. If the new pod never becomes ready (for example a crash loop),
the load balancer never sends it traffic and the old test passes in
**1,000 of 1,000** runs.

## Root cause
- During a rolling deploy the load balancer mixes old and new pods. With 1
  new pod of 10, most smoke requests are answered by the old release, which
  works. A 200 from an old pod says nothing about the new one.
- The test never checked **which version** answered, so "the old version
  still works" was read as "the new version works".
- It had no way to notice that the new version answered **zero** requests;
  a release that never started passed just like a good one.

## Solution
Every response carries the build's commit in an `X-App-Version` header (a
`/version` endpoint works too). `verified_smoke_test`:
1. Keeps sending requests through the load balancer and ignores every
   answer whose version is not the commit being deployed.
2. Fails at once on the first non-200 from the new version.
3. Passes only after 5 consecutive 200s from the new version.
4. Fails with "new version never answered" if that does not happen within
   300 probes.

`probe_new_instances` is the direct alternative: it calls each new pod
itself (3 requests each) and fails if any is not ready, returns an error,
or reports another version.

In the same simulation the verified test stops the broken release in
**1,000 of 1,000** runs, with only the first pod replaced, passes a good
release in **1,000 of 1,000** runs (needing at most 138 probes), and fails
a release whose pod never becomes ready.

## Trade-offs
- Testing through the load balancer needs more requests the smaller the
  new share of the fleet is (about 10 per new-version answer at 1 in 10).
  Probing new pods directly is cheaper and deterministic, but skips the
  load balancer path itself; use both, or route smoke traffic to the new
  pods with a header-based rule.
- 5 good answers catch a release that is always broken, not one that fails only
  occasionally. Keep a canary stage that compares error rates over real
  traffic before the rollout continues (see problems 003 and 144).
- The version header must come from the build itself (baked in at build
  time), not from deploy config, or a stale image can report the new commit.
- Smoke requests must be safe to repeat: use a read-only endpoint or a test
  account, never real orders.

## Run
```bash
python -m unittest -v test_solution.py
```
