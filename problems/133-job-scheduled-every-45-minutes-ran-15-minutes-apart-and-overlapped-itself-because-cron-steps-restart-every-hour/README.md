# 133 · Job scheduled "every 45 minutes" ran 15 minutes apart and overlapped itself, because cron steps restart every hour

## Problem
A warehouse service exports stock levels to a marketplace. The export used to run every
30 minutes; to stay under the marketplace's new API quota, an engineer changed the cron
entry from `*/30 * * * *` to `*/45 * * * *`, meaning "every 45 minutes". The export takes
about 20 minutes. From that day, the marketplace received half-written stock files every
hour: two exports were writing the same file at once, and some products showed stock that
had already sold, which led to cancelled orders and seller-rating penalties. The job's
own logs looked normal: every run started on schedule and finished.

## Root cause
**A cron step is not an interval.** `*/45` in the minute field means "every 45th value of
0–59, counting from 0", which is the set {0, 45}, and the count restarts every hour. Runs
happen at :00 and :45, alternately 45 and 15 minutes apart. The 20-minute export started
at :45 was still running when the :00 run started, every hour: 24 overlaps a day. The
same trap exists in every field: `0 */5 * * *` runs at 0, 5, 10, 15 and 20 o'clock, and
then again at midnight only 4 hours later. Steps behave like intervals only when they
divide the field's range (5, 10, 15, 20 or 30 for minutes).

## Solution
- `expand_field` expands a cron field exactly as cron does (lists, ranges, `*/N`, `N/step`),
  so the real run times can be checked instead of assumed.
- `lint_schedule` computes the gaps between consecutive runs across a whole day,
  including the wrap past midnight, and warns when the gaps are **uneven** or **shorter
  than the job's duration**. Run it in CI on every crontab or CronJob change.
- For intervals cron cannot express, use a **true fixed-interval scheduler**
  (`fixed_interval_run_times`: next run = previous run + interval, e.g. a systemd timer
  with `OnUnitActiveSec=45min`, or a worker loop). A 45-minute interval gives 32 evenly
  spaced runs a day and never overlaps the 20-minute job.

## Trade-offs
- A fixed interval drifts against the wall clock (runs are not at predictable times like
  :00 and :30), which matters if downstream teams expect a fixed time.
- The lint check finds schedules that cannot work; it cannot stop one run from being slow.
  Also take a lock (or `concurrencyPolicy: Forbid` in Kubernetes) so overlapping runs are
  impossible, see problem 027.
- Cron dialects differ (Quartz has a seconds field; some crons reject `N/step` without a
  range); lint against the dialect your scheduler actually uses.
- Picking a step that divides the hour (`*/30` or `*/60`) is often the simplest fix if
  the exact interval does not matter.

## Run
```bash
python -m unittest -v test_solution.py
```
