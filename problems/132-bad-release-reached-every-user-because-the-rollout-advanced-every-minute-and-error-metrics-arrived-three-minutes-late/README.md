# 132 · Bad release reached every user because the rollout advanced every minute and error metrics arrived three minutes late

## Problem
An online travel agency deploys its booking API with a progressive rollout: 10% of
traffic, then 50%, then 100%, one step per minute. Before each step the controller
checks the error rate and rolls back above 2%. A release with a broken payment client
failed one booking request in five, and the controller still promoted it to 100% in
two minutes. The on-call engineer saw the error graph jump only after the rollout had
already reported success, and rolled back by hand. Roughly ten minutes of bookings
failed for every customer.

In the simulation, a release with **20% errors reaches 100% of traffic after 120
seconds**; the first bad data point becomes visible at 180 seconds.

## Root cause
The error rate comes through a metrics pipeline (scrape interval, aggregation, query
caching) that lags about **180 seconds** behind real time. The controller treated the
latest value as "now". Each check, 60 seconds after a step, was really looking at
traffic from 2 minutes **before** that step, so it always judged the previous state of
the system. The timer (60 s) was shorter than the delay (180 s): no check could ever
see the effect of the step it was gating.

## Solution
- **Gate on data, not on the clock** (`rollout`): after each step, wait until the
  pipeline's latest complete timestamp is past `step start + 60 s bake`, then judge the
  average error rate over exactly that window.
- The broken release is rolled back at **10%**, at second 240, as soon as the first full
  minute of data at 10% is available.
- **The last step is judged too**: the rollout reports success only after a full bake
  window at 100%; a release with 3% errors (only over the line at 100%) is rolled back
  instead of declared done.
- **Fail closed**: if the metrics never catch up, the controller stops and raises
  instead of advancing on stale data.

## Trade-offs
- Rollouts get slower: a healthy release takes **720 seconds** instead of 120, because
  each of the three steps waits for the delay plus the bake time. Reducing pipeline
  delay (shorter scrape interval, a dedicated low-latency rollout metric) is the lever
  for speed, not a shorter step timer.
- A blended error rate dilutes a bad release at small steps (20% errors on 10% of
  traffic shows as 2.45%). Comparing the new version's error rate with the old version's
  directly (per-version labels) detects smaller regressions at the first step.
- Low-traffic services may not get enough requests in 60 seconds for a meaningful rate;
  bake for a minimum request count as well as a minimum time.

## Run
```bash
python -m unittest -v test_solution.py
```
