# 120 · Disk alert at 95% never fired before the database ran out of space, because 5% was reserved for root

## Problem
A SaaS company runs PostgreSQL on a 1,000 GiB ext4 volume. Monitoring had a simple rule: page
when disk usage is above 95%, with usage computed by an in-house agent as
`(total - free) / total`. One night the database started failing every write with
`No space left on device`, the application went read-only, and nobody was paged. The disk
graph showed a flat line at exactly 95.0%, just under the alert threshold.

In the tests, the volume starts with 800 GiB written and grows by 2 GiB per hour. Writes fail
at hour **75**, and the original alert **never** fires, not even after the failure.

## Root cause
ext4 reserves 5% of the blocks for root by default (`mkfs.ext4 -m 5`), so that root can still
log in, write logs and clean up a full disk. `statvfs()` reports this as two numbers: `f_bfree`
(free blocks including the reserve) and `f_bavail` (free blocks an ordinary user may use).

The agent used `f_bfree`. PostgreSQL runs as the unprivileged `postgres` user, so it can only
use `f_bavail`. When `f_bavail` reaches zero, the reserve (5% of the disk) is still free, and
`(total - free) / total` is exactly 95%. A threshold of "above 95%" can never be crossed by a
non-root writer, and a threshold of "at least 95%" fires at the moment of failure, never before.

## Solution
- **Compute usage the way `df` does:** `used / (used + available)`, rounded up. The reserve is
  left out of the denominator, so 100% means "the database can no longer write". At the
  failure point it reads 100%, and 95% of usable space is crossed with time to spare.
- **Also page on time to full:** available bytes divided by the recent growth rate. A disk that
  fills fast pages while its percentage still looks fine (600 GiB used, growing 40 GiB per
  hour, pages with under 12 hours left).
- With both, the alert fires at hour **52**, 23 hours before writes fail.

## Trade-offs
- The growth rate needs a window (for example the last 6 hours); too short and a single burst
  pages, too long and a sudden change is missed.
- You can shrink the reserve on data volumes (`tune2fs -m 1`) to get space back. It does not
  fix the alert, and on the root filesystem the reserve is worth keeping.
- XFS has no root reserve, so both formulas agree there (a test checks the no-reserve case);
  the bug appears only on filesystems that keep one. Use node_exporter's
  `node_filesystem_avail_bytes`, not `node_filesystem_free_bytes`, in Prometheus alerts.
- Inodes can run out while blocks are free; that needs its own alert (problem 029).

## Run
```bash
python -m unittest -v test_solution.py
```
