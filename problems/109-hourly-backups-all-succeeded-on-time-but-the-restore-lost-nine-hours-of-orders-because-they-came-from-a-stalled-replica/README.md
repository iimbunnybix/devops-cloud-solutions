# 109 · Hourly backups all succeeded on time, but the restore lost nine hours of orders because they came from a stalled replica

## Problem
An order database takes a backup every hour. To keep backup I/O off the
primary, the job snapshots a read replica (`replica-a`). At 00:00 that
replica's replay stalled (a long-running analytics query was holding back
replay). Nobody noticed: every hourly backup from 01:00 to 09:00 finished
within 10 minutes, and the "latest backup is less than 1 hour old" check
stayed green. At 09:30 the primary's disk failed. The newest backup had
finished at 09:10, yet it only contained data up to 00:00: the restore lost
**9.5 hours** of orders against a promised RPO of 1 hour, and the team spent
the day rebuilding orders from payment-provider exports.

## Root cause
Two assumptions, both false for a replica:
1. **"Backup finished recently" means "backup data is recent".** A snapshot
   of a replica contains what the replica has *replayed*, which can be hours
   behind the primary. The freshness check looked at the job's finish time.
2. **Any replica is a fine source.** The job always used the first replica in
   its config and never looked at its lag, even when a healthy replica
   (`replica-b`, 2 s behind) was available.

This differs from an unverified backup that cannot be restored (022) and from
retention deleting the last good backup (052): here every backup restores
fine; it just holds old data.

## Solution
`solution.py`:
1. **Record `data_as_of`** in every backup: the commit time of the newest
   transaction the source had applied when the snapshot was taken.
2. **`backup_is_fresh`** compares `now - data_as_of` with the RPO. In the
   test the first stale backup (01:10) is flagged the moment it finishes (its data is already 70 minutes old),
   instead of the problem staying hidden until a restore.
3. **`choose_backup_source`** skips replicas lagging more than 5 minutes,
   prefers the least-lagged one, and falls back to the primary if no replica
   qualifies (raising if there is no primary). With the fix the 09:00 backup
   comes from `replica-b` and the same failure loses 30 minutes and 2 seconds
   (the time since the last backup plus the replica's lag), inside the RPO.

## Trade-offs
- Falling back to the primary adds backup load to it exactly when replicas are
  unhealthy; some teams prefer to skip the backup and page instead. The
  freshness check pages either way.
- `data_as_of` must come from the database (e.g. PostgreSQL's
  `pg_last_xact_replay_timestamp()`), not the wall clock. On an idle database
  the last replayed commit is old even with zero lag, so a real check should
  also compare WAL positions or write a heartbeat row every minute.
- Snapshots alone still lose everything since the last one; continuous WAL
  or binlog archiving (point-in-time recovery) shrinks the RPO to seconds,
  but the archive's own freshness needs the same data-age check.

## Run
```bash
python -m unittest -v test_solution.py
```
