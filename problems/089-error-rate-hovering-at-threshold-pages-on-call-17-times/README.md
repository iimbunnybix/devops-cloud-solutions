# 089 · On-call was paged 17 times in one hour for a single checkout incident

## Problem
The checkout service has an alert "error rate above 5%", evaluated once a
minute. During a partial payment-provider degradation the error rate sat
right around the line for an hour, wobbling between about 3.6% and 6.4%
(mean 4.8%).

Every evaluation that came in under 5% resolved the alert and sent a
"resolved" message; the next one above 5% fired a brand-new page. In the
simulation in `solution.py` (one sample per minute, 10 healthy minutes, 60
minutes hovering at 5% ± 1.5%, 20 healthy minutes) the alert sent **17
pages and 17 resolves** for one incident. The engineer on call acknowledged
the same problem over and over, could not tell if it was getting better or
worse, and the team's pager-fatigue numbers made the incident look like 17
separate ones in the weekly review.

## Root cause
The rule used **one threshold for both firing and resolving**, with no
memory. A metric that hovers near a threshold crosses it in both directions
again and again, and each upward crossing is treated as a new incident.
A pending duration ("must be above 5% for N minutes") only delays the first
page; it does nothing about the resolve-and-refire cycle once the alert is
firing.

## Solution
`HysteresisAlert` keeps state and treats firing and resolving differently:

1. **Hysteresis.** It fires above 5% but only counts a value as "recovered"
   when it is below a lower resolve threshold of 4%. Values in between keep
   the alert firing and restart the recovery clock.
2. **Resolve delay** (like Prometheus `keep_firing_for` or a "resolve after
   N minutes" setting). The value must stay below 4% for a full 10-minute
   window before the alert resolves.

On the same series the fixed alert sends **1 page** (at t = 720 s, the same
moment the original first paged) and **1 resolve** at t = 4,800 s, ten
minutes after the error rate returned to normal at t = 4,200 s.

Both parts matter: on this series hysteresis alone (no delay) still sends
**10 pages**, because the value sometimes drops below 4% for a single
minute. `naive_evaluate` keeps the original rule for comparison.

## Trade-offs
- The "resolved" message arrives later (here 10 minutes after recovery),
  so dashboards and status pages driven by alert state lag too. Show the raw
  metric next to the alert.
- A real second incident that starts during the resolve window is merged
  into the first one instead of paging again. Keep the window short
  compared with how long engineers stay engaged after an incident.
- Picking the resolve threshold needs data: too close to the fire threshold
  and it still flaps, too low and a service that settles at a new, slightly
  worse normal never resolves.
- Smoothing the metric (a longer rate window) or SLO burn-rate alerts reduce
  flapping at the source; hysteresis is still useful on top of them.

## Run
```bash
python -m unittest -v test_solution.py
```
