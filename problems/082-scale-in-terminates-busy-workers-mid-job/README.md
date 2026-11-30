# 082 · Every evening scale-in restarted customers' video exports from zero, doubling wait times

## Problem
A video platform transcodes uploads on an autoscaled worker fleet. Jobs take
up to 20 minutes. Each evening, as traffic dropped, the autoscaler removed
instances, and support tickets followed: "my export was at 90% and started
again". Median export time in the evening was almost twice the daytime
figure, although the fleet was less loaded. Retried jobs also cost compute
twice.

## Root cause
The autoscaling group used a **"newest instance first"** termination
policy (chosen so that old instances stay warm) and terminated the chosen
instances **immediately**. The newest instances are exactly the ones that
just picked up fresh, long jobs. Nothing checked whether a worker was busy,
and the scheduler kept sending jobs to instances about to be terminated.

In the reproduction a 6-worker fleet has 2 idle workers, yet removing 2
workers terminates `w6` and `w5`, losing jobs `j-c` and `j-d`, each with
20 minutes left.

## Solution
Scale-in becomes "choose, drain, then terminate":
1. `choose_workers_to_remove` orders candidates by
   *(idle first, soonest `busy_until`, fewest jobs, id)*. In the
   reproduction it picks the idle `w1` and `w3`; a third removal would pick
   `w2`, whose job ends in 2 minutes.
2. `start_draining` marks them `draining`; `assignable_workers` excludes
   them, so the scheduler sends them no new work.
3. `ready_to_terminate` returns a draining worker only when it is idle, or
   when `DRAIN_TIMEOUT_SECONDS` (30 min) has passed, so a stuck job cannot
   keep an instance alive forever.

On a cloud autoscaler this maps to scale-in protection on busy instances
(or a termination lifecycle hook that waits for the worker to finish), with
the worker removing its own protection when it becomes idle.

## Trade-offs
- Capacity goes down later than the autoscaler wanted, so you pay for
  draining instances for up to the drain timeout.
- `busy_until` relies on job time estimates. If estimates are poor, use
  "fewest running jobs" or job progress instead.
- Very long jobs (hours) need checkpointing, so a terminated worker's job
  resumes on another worker. Draining alone is not enough if spot
  instances can be taken away with two minutes' notice.
- The drain timeout loses the stuck job. That is intentional: a job stuck
  for 30 minutes is likely broken anyway, and it is retried.

## Run
```bash
python -m unittest -v test_solution.py
```
