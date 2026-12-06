# 094 · One region went down and took the other two with it, although every region's capacity dashboard was green at 65%

## Problem
A ticketing site runs in three regions behind latency-based DNS. Each region
was sized the same way: its own evening peak must stay under 75% of capacity,
with an alert if it does not. At peak, all three sat at a comfortable 65%:

| Region | Instances (50 rps each) | Capacity | Own peak |
|---|---|---|---|
| us-east | 20 | 1,000 rps | 650 rps |
| us-west | 12 | 600 rps | 390 rps |
| eu-west | 16 | 800 rps | 520 rps |

During a concert on-sale, us-east lost its load balancers. DNS did what it was
built to do and sent us-east's users to the nearest healthy region, us-west.
us-west now had **1,040 rps on 600 rps of capacity (173%)**. Its latency
shot up, its health checks timed out, and DNS removed it as well. All traffic
from both regions then landed on eu-west: 1,560 rps on 800 rps of capacity.
Within minutes the whole site was down, from a failure in one region.

## Root cause
Capacity was planned for **normal operation only**. The 75% check asks "can
this region carry its own users?", never "can it also carry the users it
receives when a neighbour fails?".

Two things made it worse than "a third more traffic":
- Latency or geo routing sends a failed region's users to its **nearest**
  survivor, not evenly across all survivors. One region absorbs the whole
  load.
- Overload is contagious. A region pushed past capacity fails its health
  checks, and its traffic moves on to the next region, which is then
  overloaded too. `simulate_cascade` reproduces this: losing us-east ends with
  all three regions down.

## Solution
`capacity_plan` in `solution.py`:

1. For every possible single-region loss, `route_traffic` moves each failed
   region's users to the first healthy region in its real failover order.
2. `worst_case_load` keeps, for each region, the highest load it would carry
   in any of those scenarios (or in normal operation, if higher), and which
   loss causes it.
3. The required instances are that worst load divided by an 85% target
   utilization, rounded up. Regions are never planned smaller than today.

For the fleet above:

| Region | Worst case | Caused by losing | Instances now → needed |
|---|---|---|---|
| us-east | 1,170 rps | eu-west | 20 → **28** |
| us-west | 1,040 rps | us-east | 12 → **25** |
| eu-west | 520 rps | (never receives failover) | 16 → 16 |

With 21 more instances, losing any single region stays contained: the
survivors run at most about 84% and no cascade happens (tested for each
region). Run the plan in CI against the current fleet and routing config, so a
traffic increase or a routing change that breaks N+1 is caught before the
outage, not during it.

## Trade-offs
- N+1 capacity costs money: here 21 instances on top of 48, mostly idle. A
  cheaper alternative is to change routing so a failed region's traffic is
  **split across all survivors** by weight; then each survivor needs much less
  spare capacity. The plan should be re-run for whichever policy is live.
- The model assumes peak traffic everywhere at once. Regions in different time
  zones peak at different hours; planning with per-hour traffic is cheaper but
  more complex.
- Only single-region losses are covered. Losing two regions, or a shared
  dependency (a global database, DNS provider), needs separate planning.
- Autoscaling does not replace this. Scaling out takes minutes, and an
  overloaded region often fails its health checks long before new instances
  are ready. Load shedding in each region (reject excess quickly instead of
  timing out) is the other half of stopping a cascade.

## Run
```bash
python -m unittest -v test_solution.py
```
