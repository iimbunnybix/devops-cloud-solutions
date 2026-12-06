# 093 · A one-line routing-rule change took down all six regions at the same minute, leaving nowhere to fail over

## Problem
A web company serves 50,000 requests a minute from six regions. Code releases
go through canaries and a slow rolling deploy. Routing rules for the edge
proxies, though, are "just config": a fast-path tool writes the new version
to a global key, and every region picks it up within seconds, because quick
config changes are what on-call needs during incidents.

One Tuesday a routine rules change contained a regex that matched almost every
path and sent it to a backend pool that does not exist. All six regions began
failing about 90% of requests in the same minute. Regional failover, the
usual answer to a regional outage, did nothing: every region was broken. It
took 15 minutes for a human to connect the outage to the config change and
push the previous version back.

In the simulation (`test_solution.py`) that global push costs **674,250**
failed requests beyond a normal day's errors.

## Root cause
The rollout had **no blast radius limit**. Regions are independent failure
domains for hardware and networks, but the config pipeline joined them back
together: one push changed all of them at once. There was also no automatic
check after the push, so detection waited for a human.

Large public outages have followed exactly this pattern (a global
configuration or rules push rather than a code deploy), which is why config
changes deserve the same staged rollout as code.

## Solution
`staged_rollout` in `solution.py`:

1. **Waves, smallest first.** The plan lists regions in waves. `validate_waves`
   rejects a plan that misses a region, repeats one, or whose first wave
   carries more than `MAX_FIRST_WAVE_SHARE` (10%) of traffic, because the first
   wave is the worst case for a bad change.
2. **Bake and watch.** After each wave it waits `BAKE_MINUTES` (10) and checks
   the error rate of *every* region changed so far, compared with that region's
   own error rate just before the change (so a region that always has some
   errors is not blamed on the config).
3. **Automatic rollback.** If any changed region is more than 2 percentage
   points above its baseline for two minutes in a row, every changed region is
   put back on **its own** previous version, newest first, and the rollout
   stops.

Results from the tests, same traffic and same bad config:

| Rollout | Regions broken | Minutes broken | Extra failed requests |
|---|---|---|---|
| Global push, human rollback | 6 | 15 | **674,250** |
| Staged, auto rollback | 1 (4% of traffic) | 2 | **3,596** |

A bug that only breaks one region (here a locale bug in `ap-south`, 20% of
traffic) is caught in the third wave after 22 minutes of rollout: **17,980**
extra failures instead of 134,850 for a global push with a 15-minute human
rollback, and the regions changed before it are rolled back too.

## Trade-offs
- A good change now takes `waves × bake time` (30 minutes here) instead of
  seconds. Keep a separate, audited "break glass" path for emergencies, and make
  it the exception that pages someone, not the default tool.
- The health check only sees what error rate sees. A config that silently
  routes traffic to the wrong place with 200 responses needs its own signal
  (synthetic checks, business metrics).
- Problems that appear later than the bake time (a daily job, a cache expiring
  after an hour) slip through. Longer bakes for risky config types, or keeping
  the last wave small too, reduce this.
- Rollback assumes the previous config is still valid. A change that also
  migrated data or state cannot always be undone by re-applying old config.
- This is about blast radius across regions; within a region the canary
  analysis of problem 003 still applies.

## Run
```bash
python -m unittest -v test_solution.py
```
