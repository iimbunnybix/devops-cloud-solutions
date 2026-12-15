# 111 · Every release failed its canary because brand-new pods were compared with pods warmed up for days

## Problem
A team added an automated canary gate: new pods take a little traffic for 15
minutes, and the release is rolled back if their mean latency is more than 10%
above production. From the first day almost everything was rolled back, even a
release that changed only a comment. After a week engineers skipped the gate
"because it is always red", and a release that really was slower went out.

In the simulation, **200 of 200** releases with no change at all are rolled
back. They appear **33-49% slower** than production.

## Root cause
The comparison changed two things at once: the version **and the age of the
pods**. Production pods had been running for nine days with full caches, open
connections and compiled code. Canary pods had just started. In the model a new
pod answers in 140 ms, 102 ms after 10 minutes, and 80 ms once warm. The gate
measured the cold start and blamed the release.

Raising the threshold does not help. To accept cold pods it would have to be
near 50%, and a canary measured after warming up could then be 30% slower and
still pass.

## Solution
- `canary_gate` starts **two** small groups at the same moment: canary pods with
  the new version and baseline pods with the *current* version. Both are equally
  cold, so the version is the only difference left.
- `check_started_together` raises `UnfairComparison` if the groups started more
  than a minute apart, so nobody can quietly return to comparing with the fleet.

With the fix, 200 of 200 unchanged releases are promoted (measured ratio
0.96-1.05), and 200 of 200 releases that are 30% slower are rolled back.

## Trade-offs
- It costs a few extra pods of the current version during each analysis.
- Both groups need equal size and equal traffic, because a pod's cache also warms
  up faster with more requests.
- Releases slower by less than the 10% limit can still pass: a 5% slowdown is
  promoted in all 200 runs. Use longer windows and a statistical test (problem
  003) to find smaller changes.
- A problem that appears only after hours, such as a memory leak, is not visible
  in 15 minutes; keep alerts after the rollout.
- Waiting until the canary is warm is simpler, but slows down every release and
  relies on guessing the warm-up time.

## Run
```bash
python -m unittest -v test_solution.py
```
