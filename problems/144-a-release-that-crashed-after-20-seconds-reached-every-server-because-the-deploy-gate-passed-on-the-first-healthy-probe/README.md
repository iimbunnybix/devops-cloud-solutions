# 144 · A release that crashed 20 seconds after startup reached every server, because the deploy gate passed on the first healthy probe

## Problem
A booking site's API runs on 10 VMs behind a load balancer. The deploy
script updates them one at a time and, after each one, polls `/health`
every 2 seconds until it answers OK, then moves to the next server. A
release added a background job that read a new config key and crashed the
process about 20 seconds after startup; the supervisor restarted it 10
seconds later, and the cycle repeated. The deploy reported **success**, and
for the next 25 minutes, until someone rolled back by hand, every server was
in a crash loop and customers saw intermittent 502s.

In the tests the whole 10-server rollout finishes after **20 seconds**,
before the first server has crashed even once. Afterwards each server is
healthy only **two thirds** of the time (up 20 s, down 10 s).

## Root cause
The gate answered the question "did the new process start?", not "is the
new process working?". A single OK probe right after startup says nothing
about failures that need time: crashes in background jobs, memory leaks,
connection pools that break on first refresh, caches that expire. And
because the supervisor restarted the process automatically, a probe that
happened to land in one of the "up" windows would still pass later, so even
a longer single wait would not have been reliable.

## Solution
`soak` replaces the single probe:
- The new instance must pass **every** probe for `SOAK_SECONDS` (60 s).
  With the crashing release the gate fails at the probe at 20 s.
- The gate records the instance's **restart counter** when the soak starts
  and fails if it changes. In the test a process that crashes at 19 s and is
  back 1 s later passes the probes at 18 s and 20 s, but the counter catches
  it.
- On failure `rolling_deploy` puts that instance back on the previous
  release and stops. With the fix the bad release touched one server for 20
  seconds and the rollout ended as `rolled_back`; a good release still
  reaches all 10 servers.

## Trade-offs
- A rollout now takes at least one soak period per batch: 10 servers × 60 s
  = 10 minutes instead of 20 seconds. Updating in batches (for example 1,
  then 2, then the rest) keeps the safety of a small first step with fewer
  soak periods.
- A soak only catches failures that happen within the soak window. Slow
  leaks need metric-based canary analysis over a longer period (error rate,
  latency, memory growth compared with the old version).
- The health endpoint must reflect real work (see liveness vs readiness
  probes); a gate that soaks a trivial `/health` that always returns OK
  proves nothing.

## Run
```bash
python -m unittest -v test_solution.py
```
