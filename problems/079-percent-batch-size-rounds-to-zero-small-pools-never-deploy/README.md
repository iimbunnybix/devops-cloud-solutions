# 079 · Security fix "deployed everywhere" but the 3-host admin pool was still running the old build a week later

## Problem
A company deploys to VM pools with an in-house rolling-deploy tool. The
default is "replace 25% of hosts per batch". An urgent security patch went
out, and the 40-host web pool finished in 4 batches. The release dashboard
showed every pool green, except that small pools' rollouts ended as "timed
out" after 50 ticks, and that status was folded into "no failures". A week
later a scan found the 3-host admin pool, the 2-host reporting pool and a
1-host cron box all still on the vulnerable build.

## Root cause
The tool computed `batch = int(hosts × 25 / 100)`. `int()` truncates, so every
pool with 1-3 hosts got a batch size of **0**. Each tick "updated" zero hosts,
no step ever failed, and the loop spun until its tick limit. Big pools
always rounded to a positive number, so the tool's tests (run against a
large staging pool) never hit this.

## Solution
`plan_rollout`:
1. Validates the percentage (1-100) and the pool size (> 0) up front, so a
   setting that can never make progress fails at plan time, not after a
   silent timeout.
2. Rounds **down** to protect capacity on big pools (40 hosts → 10 per batch,
   unchanged), but never below **1 host**. The 3-host pool now finishes in 3
   ticks and never has fewer than 2 hosts serving.
3. When one batch would cover the whole pool (a single-host pool), switches
   to **surge**: start the new host before stopping the old one, so the pool
   never drops to zero.

The tests check that every pool size from 1 to 100 completes.

## Trade-offs
- For a 2-host pool, one host per batch is 50% of capacity. If one host
  can't carry the load, use surge for every small pool and accept the
  short-lived extra host's cost.
- Kubernetes Deployments handle this internally. `maxSurge` rounds up,
  `maxUnavailable` rounds down, and if both resolve to 0 the controller uses
  1 unavailable. Custom tools and scripts have to add that rule themselves.
- The bigger lesson is reporting: "timed out with zero hosts updated" must
  show as a failure. Make the dashboard compare each pool's running build
  with the target build instead of trusting the tool's exit status.

## Run
```bash
python -m unittest -v test_solution.py
```
