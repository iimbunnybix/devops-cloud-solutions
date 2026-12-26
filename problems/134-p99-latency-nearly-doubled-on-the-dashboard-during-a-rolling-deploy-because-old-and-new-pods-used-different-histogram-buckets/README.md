# 134 · p99 latency nearly doubled on the dashboard during a rolling deploy, because old and new pods used different histogram buckets

## Problem
A checkout service exports request latency as a Prometheus histogram. A release changed
the bucket boundaries from `0.1, 0.25, 0.5, 1, 2.5, 5, 10` seconds to
`0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1` to see more detail below one second. Halfway
through the rolling deploy, the fleet dashboard's p99 jumped from about 0.55 s to almost
1 s and the median from 0.16 s to 0.30 s. The automated canary check read this as a
regression and rolled the release back; the next attempt did the same. Two days went
into profiling code that had not become slower at all.

## Root cause
The dashboard query summed bucket counts **by `le` across all pods**, then estimated
quantiles from the result (`histogram_quantile(0.99, sum by (le) (rate(...)))`). With old
and new pods side by side, a boundary that exists only in one layout counts only that
half of the fleet: `le=0.5` (shared) holds 29,643 of 30,000 requests, but `le=0.75` (new
pods only) holds 14,941. The merged "cumulative" histogram goes **down** as `le` goes up,
and linear interpolation inside these broken buckets produced a p99 of 0.995 s (true value
0.553 s) and a median of 0.303 s (true value 0.162 s) in the reproduction, with three
old and three new pods serving identical traffic.

## Solution
- `safe_merge` sums only the boundaries that **every** histogram exports
  (`common_boundaries`; here 0.1, 0.5, 1 and +Inf). At those bounds each pod's count is
  exact, so the merged histogram is truly cumulative.
- It returns the boundaries it dropped, so a dashboard or alert can say "bucket layouts
  differ across instances" instead of silently drawing a wrong line.
- The coarser merge estimates p99 at 0.580 s: blurred by wider buckets, but in the same
  0.5–1 s bucket as the true 0.553 s, and no longer a false regression.
- Once the rollout finishes and every pod uses the new layout, nothing is dropped and the
  merge equals the plain sum.

## Trade-offs
- Merging on the shared boundaries loses resolution for as long as layouts differ; if
  they share no useful boundaries, the estimate can be very coarse. Keep the old
  boundaries as a subset of the new ones when changing buckets, so the transition loses
  little.
- Alternatively export the new layout under a **new metric name** and switch dashboards
  after the rollout; this avoids mixing at the cost of a gap in history.
- Native (exponential) histograms in Prometheus and OpenTelemetry merge across different
  resolutions automatically, removing the problem for new instrumentation.
- Canary analysis should compare canary pods with baseline pods using the same metric
  layout (see problem 111), not a fleet-wide aggregate that includes both.

## Run
```bash
python -m unittest -v test_solution.py
```
