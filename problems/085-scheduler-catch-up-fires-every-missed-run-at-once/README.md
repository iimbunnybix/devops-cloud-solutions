# 085 · After a six-hour scheduler outage, 72 copies of the usage-sync job started in the same second

## Problem
A billing platform runs a `usage-sync` job every 5 minutes. Each run pulls
the last 5 minutes of metered usage from a partner API and upserts it into
the billing database; a normal run takes about 40 seconds.

The scheduler's own database volume filled up overnight and the scheduler
was down for six hours. When it came back it looked at its last recorded
tick, saw every run it had missed, and started all of them: **72 runs in
the same second**. The partner API answered with HTTP 429 for most of them,
the runs retried, and the billing database spent the next hour at 100% CPU
serving 72 overlapping upserts. Checkout, which shares that database,
timed out for 25 minutes, turning a quiet scheduler outage into a
customer-facing one.

## Root cause
The scheduler's misfire behaviour was "run every missed tick". That is the
default in several schedulers (for example Airflow's `catchup=True`, or a
hand-written loop that walks from the last tick to now). It is harmless
when the scheduler is healthy, because only one tick has passed at each
check, so nobody notices it until the first long outage. Nothing limited
how many runs a single check could start, and the missed runs were
independent copies instead of one run over the missed period.

`naive_due_runs` reproduces it: with the last tick six hours ago it returns
72 runs to start immediately.

## Solution
`plan_runs` applies an explicit misfire policy and never returns more than
one run:

- **COALESCE** (for jobs that must not lose data, like `usage-sync`): all
  missed ticks become one run whose data window starts where the last run
  stopped and ends at the newest tick. In the test it covers exactly the
  same 6 hours of data as the 72 naive runs, in one pass.
- **SKIP_LATE** (for jobs whose old runs are worthless, like refreshing a
  dashboard cache): only the newest tick may run, and only if the scheduler
  is within a start deadline (2 minutes by default, like Kubernetes
  CronJob's `startingDeadlineSeconds`). `next_last_tick` still advances
  past the skipped ticks so they are not retried on every later check.
- A clock that steps backwards starts nothing, and a non-positive interval
  is rejected instead of looping forever.

## Trade-offs
- COALESCE needs a job that accepts a variable window. A job written to
  always process "the last 5 minutes" must be changed first, and one huge
  catch-up run can itself be slow; split very long gaps into a few
  sequential chunks if a single run would take too long.
- SKIP_LATE deliberately loses runs. Use it only where the next run makes
  the old one redundant, and alert on skipped runs so the gap is visible.
- This plans runs on one scheduler. If several scheduler replicas run it,
  they still need a lock or leader election so only one of them starts the
  catch-up run.
- Overlap protection (problem 027) is still needed: a coalesced run that
  takes longer than the interval must not have the next tick start on top
  of it.

## Run
```bash
python -m unittest -v test_solution.py
```
