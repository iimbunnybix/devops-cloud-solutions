# 083 · API p99 latency jumped past 100 ms while the pods' CPU dashboard showed them at a third of their limit

## Problem
A product-catalog API runs on Kubernetes with `resources.limits.cpu: 2` and
an 8-thread worker pool per pod. Most of the time it serves a few requests
per 100 ms, but each page load fans out into 14-18 parallel API calls that
arrive within 2 ms of each other. After the team lowered the limit to "save
cost, we only use a third of it", the latency SLO started failing: p99 went
from 43 ms to 117 ms, and about one request in five took 100 ms or more.
The CPU dashboard (1-minute averages) showed the pods at 0.68 of 2 cores,
so everyone looked for the problem in the database instead.

## Root cause
A CPU limit is enforced by the Linux CFS bandwidth controller: the cgroup
gets a **quota** of `limit × 100 ms` of CPU time per **100 ms period**. A
2-core limit is 200 ms of CPU per period, shared by all threads. A burst on
8 threads uses 8 ms of quota every millisecond, so it spends the whole quota
in 25 ms, and then **every thread is frozen until the next period starts**.
Requests in the burst wait up to ~75 ms doing nothing. Averages over a
minute cannot show this: the container is idle in most periods.

The simulator (`simulate`, 1 ms steps, one minute of seeded traffic,
2,701 requests, 15 ms of CPU each) reproduces it:

| Limit | Average CPU | Throttled periods (`nr_throttled/nr_periods`) | p99 latency |
|---|---|---|---|
| none | 0.675 cores | 0 / 600 | 43 ms |
| 2000m | 0.675 cores (34%) | 69 / 600 (11.5%) | 117 ms |
| 1000m | 0.674 cores (67%) | 213 / 600 (35.5%) | 404 ms |

With 2000m, 533 of 2,701 requests took 100 ms or more (none did without a
limit). `naive_limit_is_enough` ("average < limit") approves both 2000m and
1000m.

## Solution
1. **Measure throttling, not averages.** `simulate` counts the same values as
   cgroup `cpu.stat`: `nr_periods` (periods with work to run) and
   `nr_throttled` (periods that ran out of quota).
2. **Size the limit from per-period peaks.** `recommend_limit_millicores`
   takes CPU used per 100 ms period from an unthrottled run, takes the
   **p99** (270 ms here: an 18-request burst), and rounds up to 0.1 core:
   **2700m**. With that limit there is no throttling and p99 is back to
   43 ms.
3. **Alert on the throttling ratio.** `should_alert_on_throttling` fires when
   more than 5% of active periods are throttled. It fires at 11.5% for the
   incident and stays quiet after the fix. In Prometheus with cAdvisor
   metrics:
   ```promql
   sum by (namespace, pod, container) (rate(container_cpu_cfs_throttled_periods_total[5m]))
     / sum by (namespace, pod, container) (rate(container_cpu_cfs_periods_total[5m]))
     > 0.05
   ```

## Trade-offs
- A limit sized for the p99 period is well above the average, so fewer pods
  fit per node if requests are set equal to limits. Common alternative:
  keep a CPU **request** for scheduling and remove the CPU **limit** for
  latency-sensitive services, relying on node-level fairness.
- Fewer threads (or `GOMAXPROCS` / thread pool size matched to the limit)
  make bursts spread over the period instead of burning the quota at once,
  at the cost of queuing inside the app.
- Newer kernels support `cpu.cfs_burst_us`, which lets unused quota carry
  over to absorb short bursts.
- The simulator gives each running thread a whole millisecond and runs
  queued work FIFO; the real scheduler is finer-grained, so absolute numbers
  differ, but the throttling shape is the same.
- A 5% threshold suits a latency-sensitive API; batch workloads can accept
  much more throttling.

## Run
```bash
python -m unittest -v test_solution.py
```
