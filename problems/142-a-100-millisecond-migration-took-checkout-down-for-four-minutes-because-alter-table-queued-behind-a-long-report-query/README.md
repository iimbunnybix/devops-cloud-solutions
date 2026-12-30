# 142 · A 100-millisecond migration took checkout down for four minutes, because ALTER TABLE queued behind a long report query

## Problem
A shop deploys schema migrations automatically before each release. One
migration added a nullable column: `ALTER TABLE orders ADD COLUMN
gift_note text`. On PostgreSQL 11+ that is a metadata-only change that
finishes in milliseconds, and it had taken under a second in staging.

In production the deploy hung, and at the same moment checkout started
timing out for every customer. Four minutes later everything recovered on
its own and the migration reported success. Nothing about the migration
was slow; the outage was caused by waiting.

The tests replay it: a report query reads `orders` until t = 240 s, the
migration starts at t = 5 s, and checkout sends 20 queries a second with a
5-second application timeout. Over 5 minutes, **4,603 of 6,000** checkout
queries time out and the worst one waits **235 seconds**.

## Root cause
`ALTER TABLE` needs an `ACCESS EXCLUSIVE` lock, which conflicts with every
other lock, including the `ACCESS SHARE` lock a plain `SELECT` holds. So
the ALTER had to wait for the report query to finish. That alone would be
harmless, but PostgreSQL grants table locks in queue order: a new request
that conflicts with a **waiting** request queues behind it rather than
jumping ahead. Every checkout `SELECT`, `INSERT` and `UPDATE` on `orders`
queued behind the waiting ALTER, which queued behind the report. A
100-millisecond change became a four-minute table freeze.

## Solution
- The migration runs with a lock timeout (`SET lock_timeout = '2s'` in the
  same session as the ALTER). If the lock is not granted within 2 seconds,
  PostgreSQL cancels the ALTER, removes it from the queue and the queued
  checkout queries proceed.
- `migrate_with_lock_timeout` then retries after a 30-second pause (so the
  traffic that queued drains) up to 10 attempts, and reports failure if it
  never gets the lock, so a person can find the blocking query instead of
  the deploy hanging.
- On the same replay, attempts 1 to 8 each block the table for exactly
  2 seconds, attempt 9 (at t = 261 s, after the report ended) gets the lock
  immediately, **no checkout query times out**, and the worst delay is
  **2.01 seconds**.

## Trade-offs
- Each failed attempt still pauses table traffic for up to the lock
  timeout. Choose it below the application's query timeout, and keep it
  short on hot tables.
- A busy table with constant long queries may never give the migration a
  2-second gap. Then cap query run time on the primary
  (`statement_timeout` for reporting roles), move reports to a replica, or
  schedule the migration in a quiet window.
- The model ignores the short checkout queries already running when the
  ALTER arrives; in reality the ALTER also waits for those, which is
  milliseconds. It also assumes the ALTER itself is fast: a migration that
  rewrites the table (changing a column type, adding a volatile default)
  holds the lock for its whole run and needs an online approach (new
  column, backfill in batches, swap).
- `CREATE INDEX CONCURRENTLY` and `NOT VALID` constraints exist precisely to
  avoid long exclusive locks; tools such as migration linters can flag
  statements that take them.

## Run
```bash
python -m unittest -v test_solution.py
```
