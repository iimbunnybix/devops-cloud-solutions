# 116 · 600 waiting jobs started 100 workers, because every new worker made the queue look longer

## Problem
A team processes video uploads with workers that share one queue. An autoscaler looks at the
number of waiting jobs and plans one worker per 100 jobs. For 600 jobs that should give 6
workers.

One morning the platform ran 100 workers, the configured maximum, for a queue of only 600
jobs. The graph showed how it got there: 2, 12, 72, 100. The shared database ran out of
connections, and the cloud bill for the day was many times higher than usual. Even when the
queue was almost empty, the number did not go down.

## Root cause
Each worker reported the length of the **shared** queue, and the autoscaler **added up** the
reports:

- 2 workers report 600 each: the sum is 1,200, so 12 workers are started.
- 12 workers report 600 each: the sum is 7,200, so 72 workers are started.
- 72 workers report 600 each: the sum is 43,200, so the maximum of 100 is reached.

Adding up is right for things each worker does itself, such as "jobs I finished". The queue
length is one fact that everybody sees. Worse, the result of the calculation changes its own
input: more workers give a bigger sum, and the bigger sum asks for more workers.

## Solution
- `current_queue_length` takes the **largest** recent report instead of the sum. The same
  queue now gives 6 workers and stays at 6, whether 2 or 100 workers report.
- Reports older than 60 seconds are ignored. Otherwise the last report of a stopped worker
  would keep the number high.
- Without any recent report the number of workers stays as it is. "No data" must not be read
  as "empty queue".

## Trade-offs
- Cleaner still: let one separate process, or the queue itself, report the length once. Then
  nobody can add it up by mistake, but that process has to be monitored.
- With several queues, take the maximum per queue first and then add the queues together. In
  Prometheus: `sum(max by (queue) (queue_length))`.
- The largest report can be slightly too high. One extra worker is cheap here.
- The queue length says nothing about how long a job takes. "Minutes of waiting work" is a
  better number if jobs differ a lot.
- Keep a maximum in any case. Here it was the only thing that stopped the growth.

## Run
```bash
python -m unittest -v test_solution.py
```
