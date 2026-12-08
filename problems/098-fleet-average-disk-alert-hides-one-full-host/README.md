# 098 · 5% of photo uploads failed for an hour while the fleet disk alert showed 57% and stayed green

## Problem
A photo-upload service runs on 20 identical hosts behind a round-robin load
balancer. Each host writes the uploaded file to local disk before moving it
to object storage. Disk usage sits around 55% on every host.

The disk alert was written as "page when average disk usage across the
upload fleet is above 85%". During a debugging session someone left verbose
logging on for one host, `upload-07`. Its disk grew by half a percentage point
per minute, from 60% to 100% in **80 minutes**. From then on every upload
routed to that host failed with "no space left on device": **5%** of all
uploads, for every customer, until support escalated the complaints.

The alert never fired. With one host full and the other 19 at 55%, the fleet
average was **57.25%** (simulation in the tests).

## Root cause
Disk space is a per-host resource: a host cannot borrow free space from its
neighbours. Averaging it across the fleet divides one host's problem by 20,
so a single full disk barely moves the number. The average only crosses 85%
when most of the fleet is nearly full, which is a different (and rarer)
incident. The same trap applies to memory, file descriptors, inodes and
connection pools: any resource that fails per machine.

## Solution
Evaluate the threshold **per host** and group the result:

- `per_host_disk_alert` checks every host against 90% and returns one
  `DiskAlert` listing all hosts over the line, plus the worst one. Grouping
  keeps a fleet-wide problem (a bad config filling every disk) to one page
  instead of 20.
- In the simulation it fires at **minute 61**, **19 minutes** before the disk
  is full, and names `upload-07`, so on-call knows exactly where to look.
- `fleet_average` is still useful on a capacity-planning dashboard ("do we
  need bigger disks next quarter?"), just not as the paging signal.

In Prometheus terms: alert on `node_filesystem_avail_bytes` per `instance`
(no `avg()` across instances) and let Alertmanager group the firing alerts by
service.

## Trade-offs
- Per-host alerts on a 1,000-host fleet can be noisy if one host is always a
  bit odd. Grouping helps; so does fixing or replacing the odd host instead of
  raising the threshold for everyone.
- A static 90% threshold gives little warning when a disk fills fast, and
  pages needlessly on huge disks that sit at 91% for months. A fill-rate
  forecast ("full within 4 hours", problem 004) is a better trigger; this
  problem is about evaluating per host, which the forecast needs too.
- `max()` across hosts gives the same "something is full" signal in one
  series but loses which hosts, and how many; the grouped alert keeps both.
- The load balancer kept sending traffic to the broken host. A health check
  that verifies the upload path can write (problem 068 covers static health
  files) would have taken it out of rotation automatically.

## Run
```bash
python -m unittest -v test_solution.py
```
