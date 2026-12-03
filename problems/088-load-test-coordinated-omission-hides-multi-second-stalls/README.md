# 088 · The load test reported p99 = 5 ms, then real users hit 2-second freezes in production

## Problem
Before every release, a team runs a 60-second load test against the order
service: 100 requests per second, release gate "p99 below 50 ms". A new
release changed the JVM heap settings and passed easily: **p99 = 5 ms,
p99.9 = 5 ms**. In production, users reported the app "freezing" for a
couple of seconds about once a minute, and the latency dashboard (fed by
the load balancer, not the test tool) showed p99 near 2 seconds.

The cause was a 2-second garbage-collection pause. The load test had been
hitting it too; its report just did not show it.

In the simulation (one request every 10 ms on one connection, 5 ms service
time, a 2 s stall at t = 30 s), the original report has **one** sample over
1 s out of 6,000, and only the maximum (2,005 ms) hints at a problem.

## Root cause
**Coordinated omission.** The generator sends a request, waits for its
response, then sends the next one. During the stall it is stuck waiting,
so the ~200 requests it was supposed to send in those 2 seconds are never
sent; when the server recovers, the generator records one slow sample and
then fires the overdue requests back-to-back, each measured from its
(late) actual send time and so looking fast.

The tool slowed down in step with the system and left out exactly the
samples that mattered. Real users do not coordinate like that: those who
arrive during the pause all wait.

## Solution
`solution.py` keeps the same closed-loop generator and changes what is
measured:

1. `corrected_latencies` measures each request from its **intended** send
   time (its slot in the schedule) to its completion. That is the latency a
   user arriving on schedule would have seen, and the same correction wrk2
   and HdrHistogram's `recordValueWithExpectedInterval` apply. The corrected
   report shows **p99 = 1,705 ms, p99.9 = 1,980 ms**, and **201** requests
   over 1 s, while the median stays 5 ms.
2. `schedule_lag_report` says how far the generator fell behind: **397**
   requests went out more than 10 ms late, the worst by 1,995 ms. A non-zero
   value means the test did not apply the load it claims, and the gate
   should treat that as a failure or at least a warning.

`naive_latencies` keeps the original measurement for comparison. With no
stall both measurements are identical, so the correction costs nothing on a
healthy run.

## Trade-offs
- Measuring from the intended time assumes arrivals follow the schedule,
  which is right for user traffic (open-loop) but not for a batch client
  that genuinely waits for each reply; for that client the naive number is
  its real experience.
- An open-loop generator (send on schedule regardless of replies, many
  connections) avoids the problem at the source but needs enough
  connections or async I/O to keep sending during a stall.
- Always look at the maximum and at the generator's own lag, not only
  percentiles. A max of 2 s next to p99.9 of 5 ms is a red flag on its own.
- A 60-second test may miss a pause that happens every few minutes; run long
  enough to cover GC cycles, compactions and cron jobs.

## Run
```bash
python -m unittest -v test_solution.py
```
