# 140 · Log error alert paged after a shipper backlog and stayed silent during a real outage, because it counted logs by arrival time

## Problem
A payments API writes about 100 log lines a minute per instance, of which about
5 are `ERROR` (declined cards, client timeouts). A log agent ships them to the
central log system, normally within 10 seconds, and an alert pages on-call when
more than 50 `ERROR` lines are counted in one minute.

One night the agent lost its connection to the log system for 20 minutes and
buffered everything. When it reconnected it delivered all 20 minutes at once.
The alert counted 100 ordinary errors in a single minute and paged for an
outage that did not exist. A few weeks later the same kind of stall overlapped
a real outage (80 errors a minute for 5 minutes): the alert was silent while
customers were failing, and its page after the backlog looked exactly like the
earlier false alarm, so on-call treated it as noise.

The tests model two hours of logs with the agent stalled from minute 60 to 80.
The old rule pages once, at minute 81, in both cases: with only normal errors
and with a real outage in minutes 65-69.

## Root cause
The alert asked "how many error lines did the log system *receive* in the last
minute?" and treated the answer as "how many errors *happened*". Those are the
same only while shipping delay is small and steady. Any backlog moves errors
from the minutes they happened into the minute they arrived: quiet minutes look
healthy (nothing arrives), and the flush looks like a spike. Every line carries
its own event timestamp; the alert ignored it.

## Solution
`EventTimeAlerter` in `solution.py`:

- **Bucket by event time.** Each `ERROR` line is counted in the minute its
  `event_time` falls in, whenever it arrives.
- **Judge a minute only when it is complete.** The watermark is the newest event
  time received minus an allowed lateness of 2 minutes. A minute is judged (and
  pages if it had more than 50 errors) only once the watermark has passed its
  end, so a minute is never judged while its lines are still in a buffer. With
  normal 10-second delays an outage starting at minute 30 pages at minute 34.
- **Make blindness visible.** When the newest event received is more than the
  allowed lateness behind the clock, the alerter raises one `logs_delayed`
  signal (no logs at all counts too). In the backlog test it fires at minute
  62, two minutes into the stall.
- Lines for minutes already judged are counted in `too_late_lines` instead of
  being silently dropped.

With the same data, the backlog of normal errors pages no outage, only
`logs_delayed` at minute 62. The real outage hidden in the backlog is reported
as outage minutes 65, 66, 67, 68 and 69 as soon as the backlog arrives, so the
page says when the outage happened, and on-call already knew since minute 62
that the monitor was blind.

## Trade-offs
- Every page is delayed by the allowed lateness. A larger allowance catches more
  late lines, a smaller one pages sooner; pick it from the measured shipping
  delay (here 10 s normally, 2 min allowed).
- Nothing in the logs can detect an outage while the logs are not arriving.
  Metrics scraped directly from the service (request error rate) and synthetic
  checks must cover that gap; `logs_delayed` only tells you the gap exists.
- The watermark follows the newest event received. One instance with a clock
  far in the future would push it ahead and make the others' lines "too late";
  real systems track a watermark per source and take the minimum.
- Event timestamps come from the hosts' clocks, so they need NTP; a host with a
  skewed clock puts its errors in the wrong minute.

## Run
```bash
python -m unittest -v test_solution.py
```
