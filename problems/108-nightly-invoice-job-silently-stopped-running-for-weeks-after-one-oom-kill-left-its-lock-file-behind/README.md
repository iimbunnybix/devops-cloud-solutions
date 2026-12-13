# 108 · Nightly invoice job silently stopped running for weeks after one OOM kill left its lock file behind

## Problem
A subscription business sends invoices from a nightly cron job on a batch
host. Because a slow run must never overlap the next one (that once sent
duplicate invoices), the job's wrapper script creates
`/var/run/invoicing.lock`, does the work, and deletes the lock. A run that
finds the lock logs "previous run still active" and exits.

At the end of the month finance noticed that revenue collected was far below
what was billed. No invoices had gone out for 28 days. The job had been
OOM-killed during an unusually large run on the 3rd. Every night since, cron
had started it, it had found the lock, and it had exited with status 0. Cron,
the job dashboard and the "job exited non-zero" alert all showed green.

In the simulation (30 nights, the job OOM-killed on night 3) the original
wrapper sends invoices on **2 of 30 nights**.

## Root cause
Two things combined:

1. **The lock's lifetime was tied to cleanup code that a `SIGKILL` never
   runs.** The OOM killer (like `kill -9`, a node crash or a power loss)
   gives the process no chance to delete its lock, so the lock outlived its
   owner forever. Nothing in the file said *who* held it, so later runs could
   not tell a live run from a dead one.
2. **Skipping was reported as success.** "Another run is active" is normal
   for a minute, never for a day, but it exited 0, so no monitor could tell a
   healthy night from a blocked one.

## Solution
`safe_run`:

- **The lock records its owner**: host name, PID and start time, created
  atomically (`O_CREAT | O_EXCL`).
- **Stale locks are recovered**: a lock is stale if its PID is no longer
  running on this host, or if it is older than the job's maximum runtime
  (6 hours), which also covers PID reuse and locks from another host. A stale
  lock is replaced once; a live one is respected.
- **A lock nobody can vouch for is kept**: an unreadable lock from the old
  wrapper is not deleted on a guess.
- **Skipping exits non-zero** (75, "temporary failure"), so the job's dead
  man's switch (devops problem 007) or cron monitor alerts after the first
  missed night instead of never.

With the same OOM kill, invoices go out on **29 of 30 nights**: only the
killed night is missed, and the next night recovers on its own.

## Trade-offs
- The simplest robust alternative is a kernel-held lock: `flock(1)` /
  `fcntl.flock` on an open file descriptor is released automatically when the
  process dies, however it dies. Use it when the job runs on one host. The
  owner-record approach shown here also works for locks in shared storage or
  a database, where `flock` does not apply.
- Removing and re-creating a stale lock is not atomic: two runs that both see
  the stale lock at the same instant could both take over. For jobs started by
  one cron daemon that does not happen; across hosts use a lease in a store
  with compare-and-set (system-design problem 004).
- The maximum-runtime cut-off must be longer than any legitimate run, or a
  slow but healthy run would be treated as dead and overlapped.

## Run
```bash
python -m unittest -v test_solution.py
```
