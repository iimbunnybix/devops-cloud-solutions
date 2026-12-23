# 127 · Memory alert paged every night at 95% while the real leak went unnoticed, because page cache was counted

## Problem
A document-conversion service runs in containers with a 1 GiB memory limit. Its memory
alert fired when `memory.current / memory.max` passed 90%. Every night a batch job that
reads and compresses the day's uploads made it page between roughly 01:00 and 02:00, and
nothing was ever wrong. After a few weeks the on-call team muted the alert overnight and
then raised its threshold.

A month later a release introduced a slow leak. The service was OOM-killed repeatedly in
the afternoon, conversions failed for about two hours, and nobody was paged, because the
alert people had learned to ignore was now muted or set too high.

## Root cause
`memory.current` counts **everything** charged to the cgroup, including the **page cache**:
file data the kernel keeps in RAM after reads and drops as soon as a process needs the
memory. Reading gigabytes of files fills the cache up to the limit; that is normal and
harmless. In the tests the nightly job takes the total to 95.7% of the limit and the old
rule pages on 44 of 60 minutes, while the service itself uses 300 MiB and is never close
to an OOM kill.

The OOM killer cares about memory the kernel **cannot** reclaim: process (anonymous)
memory and active cache. Alerting on the total mixes the two, so a harmless cache gets a
page and the alert is eventually ignored.

## Solution
- Alert on the **working set**: `memory.current - inactive_file` (from `memory.stat`),
  the definition the kubelet uses for eviction and cAdvisor exports as
  `container_memory_working_set_bytes`.
- Require the ratio to stay at or above 90% for **5 consecutive samples**, so a brief
  spike does not page, and page **once** per incident until it recovers.

In the tests the nightly job no longer pages, and a leak of 4 MiB a minute pages at
minute 160, 21 minutes before the OOM kill at minute 181.

## Trade-offs
- The working set still includes active file cache, which can be reclaimed under
  pressure, so it slightly overstates the risk. That errs on the safe side.
- A sustained-ratio alert reacts late to fast growth. For fast leaks add a rate-of-growth
  alert ("hits the limit within 30 minutes at the current slope"), or watch OOM-kill
  events directly.
- Muted or raised thresholds are a symptom: when an alert pages without action, fix the
  metric instead of silencing it.

## Run
```bash
python -m unittest -v test_solution.py
```
