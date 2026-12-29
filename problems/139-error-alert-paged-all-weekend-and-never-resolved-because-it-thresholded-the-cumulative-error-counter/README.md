# 139 · Error alert paged all weekend and never resolved, while a crash-looping pod never paged, because it thresholded the cumulative error counter

## Problem
An order service exports `errors_total`, a Prometheus-style counter of failed
requests per pod. Someone wrote the page-worthy alert as `errors_total > 100`.
On a Friday evening it started firing for a pod that had been up for a week and
was completely healthy: it had collected about one harmless error every ten
minutes (client disconnects) and had just passed 100. The alert fired for the
whole weekend and could not be resolved, because the number never goes down.
On-call silenced it. On Sunday a bad config made a different pod fail most of
its requests and crash-loop, restarting every three minutes. That pod never
paged, and customers saw failed checkouts for hours.

The tests model both pods with a scrape every 15 seconds. Over a 48-hour weekend
the old rule fires on the healthy pod at **2,851** of 2,881 one-minute
evaluations (every minute after the first 30), and on the crash-looping pod
(30 errors a minute, counter never above 82 before the next restart) at **0**.

## Root cause
A counter is cumulative: its value is "errors since this process started". That
value depends on uptime as much as on health. A long-lived healthy pod
eventually crosses any fixed threshold and stays above it forever; a pod that
restarts often resets to 0 before it gets there. The rule compared an all-time
total with a threshold that only makes sense for a rate.

## Solution
`solution.py` alerts on how much the counter grew recently:

- `increase(samples)` adds up the growth between consecutive samples. A drop in
  value can only mean the process restarted, so after a drop the new value
  itself is counted (errors since the restart) instead of a negative difference.
- `windowed_increase` applies it to the samples from the last 5 minutes, and
  `is_firing` pages when more than 20 errors happened in that window. This is
  what `increase(errors_total[5m]) > 20` does in PromQL.

With the same data, the healthy pod never fires (at most 1 new error in any
5-minute window), the crash-looping pod fires at every evaluation once a full
window has passed (116 of 116, about 134 errors per window), and an alert for a
150-error burst resolves 10 minutes after it started, 5 minutes after the errors
stopped. The old rule would keep firing on that burst forever.

## Trade-offs
- A count threshold ignores traffic. 20 errors in 5 minutes is an outage for a
  quiet service and noise for a busy one; an error *ratio* (errors / requests)
  or an SLO burn-rate alert scales with traffic.
- This simple version only uses samples inside the window, so growth between
  the last sample before the window and the first one inside it is not counted.
  Prometheus extrapolates to the window edges instead, which can return
  fractional values. Either way the window must hold several scrapes.
- If a process restarts and errors again before the next scrape, the errors from
  before the restart that were not yet scraped are lost. Short windows and
  restart counts (`kube_pod_container_status_restarts_total`) cover that case.
- A crash-looping pod should also page on restarts directly; error counters
  only see errors the process lived long enough to count.

## Run
```bash
python -m unittest -v test_solution.py
```
