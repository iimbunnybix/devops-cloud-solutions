# 131 · Restore drill failed for a third of retained backups because key rotation deleted the keys they were encrypted with

## Problem
A SaaS company encrypts its nightly database backups with a data key from its key
management service. Compliance requires rotating the key every 30 days and keeping
backups for 90 days. During the quarterly restore drill, the team picked a backup from
about three months earlier: decryption failed with "key not found". They tried others.
Every backup older than 60 days was unreadable, which in the simulation is **30 of the
90 retained backups**. The backups were still listed as healthy in the backup console,
and the company had been reporting 90 days of recovery to its customers.

## Root cause
A separate key-cleanup job deleted keys **30 days after they were rotated out**, on the
assumption that nothing uses a key once a newer one is current. That is true for new
writes, but not for data already encrypted: each backup needs the key it was written
with for its whole 90-day life. Two retention policies that each looked sensible were
set independently, and the key retention (30 + 30 = 60 days at most) was shorter than
the data retention (90 days). Nothing checked that a retained backup's key still existed.

## Solution
- **Keys follow the data** (`cleanup_keys`): a retired key is deleted only when no
  retained backup references it, and expired backups are dropped before cleanup runs so
  their keys can go. In the simulation, every retained backup stays restorable after six
  months and after a year, and at most 4 keys exist at once.
- **Monitor restorability** (`unrestorable_backups`): list retained backups whose key is
  missing and alert on any. In the simulation it reports the first lost backups on day
  60, 30 days after the first rotation, instead of months later at a drill.
- Key IDs come from a counter, so a deleted key's ID is never reused.

## Trade-offs
- Cloud KMS key deletion is usually scheduled with a waiting period (often 7-30 days),
  which helps only if someone notices in time; it does not replace checking what still
  uses the key.
- Keeping keys longer slightly increases exposure if a key leaks. Envelope encryption
  (a per-backup data key wrapped by a rotating master key) lets you rotate the master key
  and re-wrap the small data keys instead of keeping old master keys.
- The only real proof is a regular automated test restore of a random old backup; a
  metadata check finds missing keys but not corrupt files.

## Run
```bash
python -m unittest -v test_solution.py
```
