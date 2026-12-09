# 099 · Log disk filled up on the API hosts even though cleanup "only kept 7 log files"

## Problem
API hosts write one application log per day to a dedicated 10,000 MiB log
volume. A nightly cleanup job keeps the newest 7 files and deletes the rest.
On normal days a file is about 500 MiB, so 7 files use 3,500 MiB and nobody
thought about it again.

During an incident an engineer turned on debug logging for a day and forgot
to turn it off until the next morning. That day's file was 20,000 MiB. The
cleanup job kept running and reporting success ("kept 7, deleted 1"), but the
7 files it kept added up to **23,000 MiB** on a 10,000 MiB volume (simulation
in the tests). The volume filled, the app's log writes failed, and on hosts
where logs shared a volume with temp files, requests started failing with
"no space left on device". It stayed that way for a week, until the debug
file finally aged out of the 7-file window.

## Root cause
The retention rule bounded the **number** of files, but the resource that
runs out is **bytes**. A count-based rule silently assumes every file is
about the same size. Log volume per day is not stable: debug levels, error
storms and traffic spikes can make one file tens of times larger than usual,
and a count rule will happily keep it for the full retention window.

## Solution
`budget_retention` keeps files by total size instead:
1. The **active file is always kept** and charged against the budget first.
   The process holds it open, so deleting it would not free any space.
2. Rotated files are walked **newest first** and kept while the running total
   stays within `budget_bytes` (8,000 MiB here, leaving headroom on the
   volume). At the first file that does not fit, it and every older file are
   deleted, so the kept history is always a contiguous recent window with no
   gaps.
3. The old count limit (`max_files`) still applies, so normal days behave
   exactly as before: 7 files kept.
4. If the **active file alone** is over the budget, deleting history cannot
   help, so the plan carries an **alert** telling a human to check the log
   level.

With one debug day the fixed job keeps the 3 newest normal files (1,500 MiB)
and deletes the 20,000 MiB debug file the night after it rotates.

## Trade-offs
- After a debug day you lose older history sooner than the "7 days" people
  expect. If logs must be kept for a set time (audit, compliance), ship them
  to central storage; local disk retention should be about protecting the
  host, not about keeping records.
- Cleanup runs nightly, so a single very large active file can still fill the
  disk between runs. Size-triggered rotation (rotate at N MiB) and a disk
  usage alert on the volume are still needed; the alert here only covers the
  case the job can see.
- Deleting the newest-first window means a huge old file is deleted before
  smaller older ones would be. An alternative is deleting only the largest
  files, which keeps more days but leaves gaps in history that confuse
  investigations.
- logrotate and journald support size limits directly (`maxsize`,
  `SystemMaxUse=`); prefer those over a custom job where available.

## Run
```bash
python -m unittest -v test_solution.py
```
