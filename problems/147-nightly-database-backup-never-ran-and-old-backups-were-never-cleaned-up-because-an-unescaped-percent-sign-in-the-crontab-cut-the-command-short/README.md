# 147 · Nightly database backup never ran and old backups were never cleaned up, because an unescaped percent sign in the crontab cut the command short

## Problem
The shop database is backed up from cron on a utility server. An engineer
wanted one file per day instead of a single `shop.sql.gz` that was
overwritten every night, tested this in an interactive shell, and pasted it
into the crontab:

```
0 2 * * * pg_dump shop | gzip > /backups/shop-$(date +%Y-%m-%d).sql.gz && find /backups -name '*.sql.gz' -mtime +14 -delete
```

In the shell it worked. From cron, at 02:00 every night, nothing happened:
no new dated file, and the 14-day cleanup never ran either. Cron mailed the
error to the local mailbox of the crontab's user, which nobody read. The
problem was found weeks later, when a bad migration had to be rolled back
and the newest backup was the last undated `shop.sql.gz` from before the
change, so every order since then had to be rebuilt from application logs.

## Root cause
In the command field of a crontab, `%` is special (man 5 crontab): every
unescaped `%` becomes a newline, and everything after the **first** `%` is
sent to the command's standard input. Only `\%` is a literal percent sign.

For the line above, `effective_command` shows what cron really ran:

- command: `pg_dump shop | gzip > /backups/shop-$(date +`
- stdin: three lines, `Y-`, `m-` and `d).sql.gz && find /backups -name '*.sql.gz' -mtime +14 -delete`

That command opens `$(` and never closes it. `sh -n` on it reports
`Syntax error: end of file unexpected (expecting ")")`, so the shell ran
nothing at all: not the dump, and not the cleanup that had been moved into
stdin. An interactive shell has no such rule, which is why the test by hand
passed.

## Solution
- `parse_cron_command` models cron's rule exactly: text before the first
  unescaped `%` is the command, the remaining `%`-separated parts become
  stdin lines joined by newlines, `\%` becomes `%`, and any other backslash
  is kept. A backslash escapes only the next character, so `\\%` still
  splits, as in cron.
- `lint_crontab_line` counts the unescaped `%` signs (3 in the backup line),
  shows the command cron would really run, and returns a fixed line with
  each of them written as `\%`. An already-escaped `\%` is left alone, so
  running the fixer twice changes nothing.
- It also advises moving the command into a script when the command is
  longer than 100 characters (the backup command is 113) or has more than 3
  `%` signs. In a script file `%` is ordinary shell and needs no escaping.
- `lint_crontab` / `fix_crontab` work on a whole crontab and skip comments,
  blank lines and `NAME=value` settings. Run the linter in CI on every
  crontab change, and keep the dead man's switch from problem 007 for jobs
  that stop for any other reason.

The fixed line runs the whole intended command with nothing on stdin.

## Trade-offs
- Some commands use `%` on purpose to pass stdin (for example
  `mail -s report ops%body`). The fixer would escape that too; review its
  output instead of applying it blindly, or mark such lines to be skipped.
- The model follows Vixie cron and cronie, used by most Linux distributions.
  Systemd timers and Kubernetes CronJobs have no `%` rule at all; moving the
  command into a script avoids the difference everywhere.
- Escaping fixes this one line, but cron still runs `/bin/sh` with a minimal
  `PATH` and no login profile; a script with `set -euo pipefail` and full
  paths guards against the next surprise too.

## Run
```bash
python -m unittest -v test_solution.py
```
